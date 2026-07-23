# Codebase Health & Scaling Roadmap

**Audit date:** 2026-07-09 · **Branch:** `witec-com-acquisition-driver` · **Method:** 6-lens code
audit graded on file:line evidence across 68 source modules.

This document is the actionable companion to `docs/planning/REFACTORING_PLAN.md`. That plan tracked the E1–E18
refactor (largely done) + the Phase-9 dead-code deletion (done). This one tracks what the audit found
was **not** finished and the order in which to fix it so the project can scale without a fourth god-file.

**How to use:** tick `[ ]` → `[x]` as items land; add a one-line dated note under the item. Do **P0
before any feature that touches spectra, gating, segmentation, or ingest.** Effort = S/M/L/XL;
payoff = low / medium / high / transformative.

> **Reconciliation 2026-07-23 — the checklist boxes lag reality; trust the prose + the CI gate, not the `[ ]`.**
> The narrative here (these updates + the progress log) is accurate, but several boxes were never re-ticked as
> items landed. Corrections:
> - **The metrics are ~2× stale — the live source of truth is `src/test_codebase_metrics.py`, not the Snapshot
>   table below.** Longest function is `napari_explorer.main()` at **803** lines (not 927) against
>   `MAX_FN_LINES = 803` (zero headroom); the `_state[`/`art[` subscript ceiling is **426** (not 422); the fast
>   suite collects ~2,850 tests. Read that test for current numbers.
> - **Done, but still marked `[ ]`:** the installable `pyproject.toml` (P2); the permutation / PCA / sensitivity
>   stats moved **off** the UI thread via `qt_worker.run_task` (P1 — so any "runs synchronously on the UI
>   thread" wording, including Risk #5, is now obsolete); float32-at-ingest + the `center_of_mass` unit-weight
>   fix (P1); the `_save_session` / `_on_run` / `_run_cellpose_setup` method conversions (P1, ratchet log
>   B2.9 / B2.17); and the scoped `mypy` gate on `core` + `analysis` (P3).
> - **Still genuinely open** (verified): the zarr/AnnData backing migration (scaffolded but unwired — the
>   transformative item; also closes the FL-reorder integrity hole and the per-point-dict scaling ceiling),
>   wiring the GUI golden into CI, nucleus-seg determinism (no seed / device-pin, yet it drives cell
>   exclusion), and the remaining ~68 pipeline `print()`s.
> - This progress log stops ~2026-07-20; since then the Machine Learning window (`analysis/ml_panel.py`, a new
>   top-level mode) and the one-import-button-per-band loader landed on `main`.

> **Update 2026-07-13 — flat-`src/` → `raman/` package migration landed.** The ~87 flat modules that
> used to sit directly under `src/` are now a namespaced package
> `src/raman/{core,session,imaging,analysis,targeting,app}/`, imported by qualified name with imports
> pointing **down** the layer order `app → targeting/analysis → imaging → session → core`. Placement was
> derived from the actual `ast` import graph (`tools/pkg_map.json`, applied by `tools/pkg_migrate.py`),
> which surfaced — but did **not** break — the pre-existing coupling: there is no top-level import cycle
> and no top-level upward edge; the residual upward references (`provenance→preprocess`,
> `session_io→stitch_montage`, `targeting↔napari_explorer`) are all *lazy*, function-scope imports. This
> resolves the "flat module layout" smell (see the old `docs/PACKAGING.md` caveat, now rewritten). It is a
> **tidiness + enforceable-layering + namespacing** change only — **no science or robustness change**, and
> deliberately mechanical (function bodies byte-identical; only import lines + a handful of `__file__`
> repo-root depths + entry-point paths changed). Behaviour-preserving, verified: the full fast suite
> (1071 passed / 11 skipped) and the GUI golden stay green, and `Save_Session_21` still loads through the
> new module paths — safe because sessions persist only JSON + `npz(allow_pickle=False)`, never a pickled
> class, so moving `preprocess.RamanPreprocessor` could not affect them. See `docs/PACKAGING.md`.

> **Update 2026-07-13 — background work unified onto one `Task` primitive; the last UI freeze fixed.**
> The app previously did background work five different ways. They are now consolidated onto
> `raman.core.qt_worker.run_task(fn, *, on_done, on_error, on_progress, group, busy, owner, name) -> Task`,
> which keeps the existing "Python daemon thread + queued Qt signal" model but adds: **keep-alive by
> construction** (a live-set holds each Task until its terminal callback, retiring the GC-dropped-callback
> footgun every caller used to guard by hand), **group auto-cancel** (`group="group-stats"` cancels the
> prior in-flight task in the group and *suppresses its stale callbacks*, subsuming the embedding
> precompute's token dict and giving re-runs correct supersession), **cooperative cancellation**
> (`task.cancel()` / `task.cancelled`), **main-thread marshaling** of result / error / `task.report(v)`
> progress, a **`busy=(widget, status_label, message)`** convention (disable + status on start, re-enable
> on any terminal callback), and a **synchronous test mode** (`set_synchronous(True)`, env
> `RAMAN_SYNC_COMPUTE=1`, which conftest sets) that runs `fn` inline for deterministic tests.
>
> - **The freeze it fixed:** the per-wavenumber permutation tests + preprocessing-sensitivity + Spearman
>   correlation in the Group-Stats and Ask "Run" handlers ran synchronously on the Qt main thread, greying
>   out the window for the whole run. Each handler now snapshots its widget/ctx/state inputs on the main
>   thread, runs the *verbatim, seeded* compute via `run_task` off-thread, and draws in `on_done` on the
>   main thread. **No science number changes** (proven: characterization tests assert the saved
>   `delta`/`p_raw`/`fwer_sig`/`fdr_sig`/`effect_size` are byte-identical to a direct `group_stats` call,
>   in both sync and real-thread modes).
> - **Retired:** 3 bespoke `_XSignals(QObject)` classes (`_EmbedPrecomputeSignals`/`embed_signals.py`,
>   `_ExBuildSignals`, `_NucSegSignals`), the 3 pump-then-block `setOverrideCursor(Wait)+processEvents()`
>   sequences in the stats handlers, and the manual per-call keep-alive lines (`_build_busy["sig"]`,
>   `_nuc_seg_sig`). `run_in_thread` stays as a thin shim over `run_task` (same signature) so the FL/BF/
>   rotate/session-save/restore callers and their tests are unchanged.
> - **Intentional exceptions (documented, not migrated):** the cellpose *mosaic* segmentation keeps
>   napari's native `@thread_worker` — a generator-based, truly-cancellable primitive whose incremental
>   `yielded`/`quit()` semantics `run_task` would only downgrade. The parallel-join session BF/FL decode
>   (two threads + `join()` inside a synchronous load) and the fire-and-forget `_prewarm_analysis_imports`
>   are different shapes than a single-`fn` task and stay as-is. The embedding precompute deliberately uses
>   **no `group=`**: cross-band-load overlap is already governed by `embed_needs_compute` + `in_flight`, so
>   its concurrency (and single-writer-per-run npz property) is identical to before.
> - **`processEvents` that stayed** (re-verified as load-bearing, NOT foldable pumps): napari splash/repaint
>   (`napari_explorer:478,547`); the synchronous cellpose fallback progress loop
>   (`targeting_segmentation:312,330`); and the "paint a placeholder/dialog before *synchronous* work"
>   pumps in the Explore sync band-build (`explore_window:_ex_show_busy`), the Clustering sync tab-build
>   (`clustering_panel`), and `_show_loading` (`targeting_window`). These paint before genuinely synchronous
>   code paths (or matter under sync-mode tests), so they are correct where they are; `busy` is the standard
>   for *newly scheduled* work.
> - **`owner=` is an accepted-but-inert param** (reserved for API stability). An owner-`destroyed`→cancel
>   wiring was tried to guard a panel-teardown use-after-free but reverted: the adversarial pass refuted the
>   teardown (panels are *stashed* under a hidden holder by `CentralWidgetSwapper`, never deleted, so
>   `on_done` always hits live widgets) AND proved the wiring leaked one Task + its result-closure's captured
>   spectra matrix per re-run (the `destroyed` connection was never disconnected). Keep-alive uses the module
>   live-set, not owner scoping.
> - **Verified:** `run_task` unit tests (sync inline; keep-alive registry; group-cancel drops the superseded
>   `on_done`, mutation-checked; progress/error marshaling; busy); 4 stats-panel characterization tests
>   (numbers byte-identical, sync + real-thread); full fast suite + GUI golden green; a fan-out adversarial
>   review (6 lenses → independent refutation) that confirmed 2 LOW async-window bugs (grouping stale-read,
>   stale Save — both fixed) and refuted 2, then a re-verify pass on the fixes. Behaviour-preserving — only
>   *where/how* work is scheduled changed.

---

## Snapshot

> **⚠ SUPERSEDED — headline refreshed 2026-07-14.** The 2026-07-09 table below is a
> point-in-time audit snapshot and its top-line numbers are now ~4× stale: the Phase-B
> decomposition this document called *"never happened"* has largely landed. **Current
> ground truth** (`src/test_codebase_metrics.py` is the CI-enforced source of truth; full
> current review in [`docs/planning/EXTERNAL_REVIEW_2026-07-13.md`](planning/EXTERNAL_REVIEW_2026-07-13.md)):
>
> | Metric | 2026-07-09 | **Now (2026-07-14)** |
> |---|---:|---:|
> | Largest module | `targeting_window` 7,329 L | **`explore_window` 2,136 L** (`targeting_window` 1,938 · `napari_explorer` 1,322) |
> | Longest function | `open()` ~7,277 L / ~219 closures | **`main()` 927 L** (CI ceiling; `targeting_window.open()` 700 · `explore_window.open()` 551) |
> | Silent-failure `except: pass` (src) | ~95 | **0** |
> | Library `print()` (non-test) | 182 | **~94** (dual-use pipeline modules; ratcheted) |
> | `art[`/`_state[` subscripts | ~528 | CI-tracked, ceiling **422** |
> | Tests collected | 580 | **1,132** |
> | `RamanDataset.validate()` enforced | 0 sites | **3 sites** (`analysis_ingest` + 2 `explore_window`) |
>
> The **verdict** and **five biggest risks** sections below are refreshed inline where stale.
> *(To stop this table drifting again, consider generating it from `test_codebase_metrics.py`.)*

### Historical snapshot (2026-07-09)

| Metric | Value | Read |
|---|---:|---|
| Total tracked Python | **33,917** lines | 24,063 src · 8,044 tests · 589 tools |
| Non-test code in 3 files | **53%** | `targeting_window` 7,329 · `napari_explorer` 3,400 · `explore_window` 2,078 |
| Real methods in the 7,329-line file | **2** | `open()` is ~7,277 lines / ~219 nested closures |
| Tests passing | **580** (20 skipped) | skips need GL + a private session bundle |
| God-file unit coverage | **~1%** | `targeting_window.py` = 7,329 code : 90 test lines |
| Silent-failure swallows | **~95** `except: pass` | + 182 `print()`; `app_logging` built, **0 adopters** |
| `art[` / `_state[` string-key subscripts | **~528** | the stringly-typed god-dict surface |
| `RamanDataset.validate()` call sites | **0** | invariant is defined but never enforced |

---

## Overall verdict — refactor status: **HALF-DONE** *(2026-07-09 — see update)*

> **Update 2026-07-14 — SUPERSEDED.** The headline claim below — "the god-file became three
> god-modules; the decomposition never landed" — no longer holds. Phase B decomposed all
> three: the longest function anywhere is now `main()` at 927 L (CI-enforced), `except: pass`
> is at 0, and `validate()` is enforced at 3 build sites. What genuinely remains is
> **finishing the decoupling** — the god-*methods* became god-*objects* with implicit
> ~120-attribute contracts (external review D6/D7) — and **building the per-point data
> model**, not killing a god-file. The 2026-07-09 text below is kept as the audit record.

It works, it's green, and the **scientific core is genuinely strong**. But the refactor's headline goal —
kill the god-file — was *renamed, not achieved*: the one ~16k-line module became **three** god-modules
whose `open()`/`main()` bodies are thousand-line stacks of nested closures, moved "verbatim." The
strangler **seams** (typed `AppState`, `RamanDataset`, hardened `session_io`, the GUI-golden harness) are
real and well-built; the **decomposition** they were meant to enable never landed. It is not yet robust,
and it will not yet scale — but it is on a recoverable path, and the fix order is clear.

**Single biggest issue:** science-affecting code (FL gating, band export, ingest alignment) sits in
untested closures behind silent error handling, so a future edit can produce confidently-wrong
significant wavenumbers with no error and no log.

---

## Genuine strengths — preserve these, do NOT re-solve

- **Publication-grade statistics (the crown jewel).** `group_stats.py` / `correlation.py` recognize that
  L2 normalization breaks the BH-PRDS assumption and compute **max-statistic FWER + permutation-FDR** from
  the same null; exact empirical `p = (count+1)/(N+1)`; shared-seed sensitivity so only preprocessing (not
  RNG) moves the answer. More careful than most published single-cell code. **Keep exactly.**
- **Clean, acyclic layering.** Only `napari_explorer` imports the three windows; no window imports another
  or a pure-analysis module. Genuine Qt-free testable seams exist (`group_stats`, `correlation`,
  `preprocess`, `cells`, `analysis_ingest`, `raman_dataset`).
- **Well-designed strangler seams.** `AppState(MutableMapping)` routes keys onto typed dataclasses while
  legacy accesses keep working; `RamanDataset` has a lossless `from_art`/`as_art`; `session_io` is
  content-hashed, incremental, atomic-replace, schema-versioned.
- **Behavioral (not tautological) tests on the pure modules.** Planted-signal tests that fire only where
  the effect was injected; hand-computed references; seed-determinism; a 14-case `central_swapper` suite.
- **Real, profiled performance work on the interactive hot paths.** Generation-based supersede/coalesce on
  the band-build worker, brush cache (6.7ms→0.08ms), debounced band-drag redraws, capped gigapixel
  overview, memmap mosaic canvas, disk-cached seeded embeddings.
- **Reproducibility discipline.** Provenance stamps (git short-commit + preprocessing params + timestamp),
  `random_state=42`, a reasoned `requirements.txt`, and a dated research notebook feeding paper methods.

---

## The five biggest risks (ranked by consequence to the science)

1. **Decomposition never happened.** *(2026-07-14: SUPERSEDED — this largely landed. Longest
   function is now `main()` 927 L, CI-enforced; the residual risk is the implicit
   ~120-attribute god-object contract, not god-functions — see external review D6/D7.)*
   Three god-functions remain (`targeting_window.open()` ~7,277 lines /
   219 closures; `explore_window.open()` ~70; `napari_explorer.main()` ~46). Closures share one mutable
   scope, so any edit can silently affect 200+ siblings — untestable, unsafe to extend.
2. **Failures are silent, in an app where silence means wrong science.** ~95 `except: pass`
   (targeting 44 / napari 40 / explore 11); `app_logging` built with 0 adopters; 182 prints.
3. **Integrity invariants checkable but never enforced.** `RamanDataset.validate()` (row-alignment +
   FL key-equality) is never called; FL isn't re-keyed by cell id. A misaligned `art` flows into the
   permutation tests + gating → confidently-wrong significant bands.
4. **No regression net on the science-affecting code.** The two biggest modules (9,407 lines, 39%) have
   only smoke tests asserting the constructor stored its args; the GUI golden **skips by default** (needs
   an env var + private session) with one interaction scenario. A fresh clone / CI exercises ~zero UI behavior.
5. **Scaling ceiling contradicts the ML/scaling rationale.** 100% eager float64 in RAM; per-point spectra
   are a dict of millions of tiny arrays; permutation + PCA + sensitivity run synchronously on the UI
   thread; the `RamanDataset` seam is cosmetic (2 `from_art` sites, no lazy backing).

---

## The checklist

### P0 — loud failure + integrity net *(do this before any new feature on spectra/gating/segmentation/ingest)*

- [ ] **Land the id-keyed FL storage (the deferred "re-key by cell id").** *(M · transformative)*
  ⚠ **ENFORCEMENT IS DONE (2026-07-10); this is the remaining storage change.** What landed: `validate()` is
  now raised at **all three** art-build sites — `analysis_ingest` (already), plus the two in
  `explore_window` that actually marry a Raman row to a fluorescence value (the BF+FL cell build and the
  Raman+FL join), neither of which validated anything before. A mis-sized or mis-keyed FL column now raises
  `DataModelError` naming the site, instead of scattering N spectra against N−1 readouts. Mutation-proved in
  the running app: dropping one FL row makes the session load fail loudly. Also **verified by reading both
  builders** that FL already aligns to obs order *by construction* — the BF+FL path iterates one `cells`
  list for both ids and FL; the Raman path joins by cell id into the spectra row order. The roadmap's
  premise that "FL isn't re-keyed by cell id" was stale for the *builders*.
  **What genuinely REMAINS:** FL is still stored as a plain column parallel to the rows, so a *reordering*
  (right length, right keys, wrong order) is undetectable — `validate()` accepts it, and it is pinned as
  such by `test_validate_does_NOT_catch_a_reordered_fl_channel`. Detecting that needs FL held per cell id,
  i.e. `obs`-indexed storage. **This is the same change as the AnnData/zarr migration (P2)** and should be
  done there, once, rather than twice. Until then the invariant holds by construction and is enforced for
  every failure mode that a length/key check can see.
- [x] **Session-scope the Results embedding cache file.** *(S · medium)* **DONE 2026-07-10, both halves.**
  *Correctness:* `embedding_cache.data_fingerprint` now hashes the FULL spectra array (dtype + shape + every
  byte, 7.7 ms on a 33.8 MB session) behind a `v2-` scheme tag, so an entry can never be served for spectra
  it was not computed from, and legacy entries are evicted on save. *(v1 hashed
  `md5(shape + spec.tobytes()[:512])` = the first 128 wavenumbers of cell 0 — 0.0015% of a real session — so
  re-merging a banded acquisition with band 1 unchanged produced an identical key and the Results tab served
  a UMAP built from different spectra.)*
  *Hygiene:* the cache file is now named for the session that owns it —
  `results_embeddings_cache_<session_key>.npz`, where `session_io.current_session_key()` is a stable hash of
  the session's absolute path, set by `read_session` before the path is first requested. Previously every
  session overwrote ONE project-wide file, and a session carrying no cache inherited the previous one's.
  Deliberately keyed the FILENAME rather than moving it into the session scratch dir (this item's original
  suggestion): the scratch dir is deleted at process exit, and the cache exists precisely so a 5–30 s fit
  survives until the same session is reopened. Six tests in `test_session_scratch.py`; mutation-proved
  (collapse the key to a constant → the "session B inherits A's coordinates" test fails). The `save_session`
  golden independently proves the load→save round-trip still finds the cache (`results_emb_path: <present>`).
- [ ] **Convert the remaining library-path `print()`s (the `except: pass` half IS done).** *(M · high)*
  ⚠ **This box was previously ticked `[x]` and that was FALSE.** Corrected 2026-07-10 after counting: the
  item bundled two jobs. The `except: pass` half is genuinely done (~97 sites; silent-failure risk #2 closed;
  10 handlers remain and are all in non-GUI modules). The `print()` half was **not** — `app_logging`'s own
  docstring says it "does NOT mass-rewrite the existing prints", and 128 library-path prints survived.
  **Done 2026-07-10:** all **57** prints on the GUI app path (`targeting_window` 29, `napari_explorer` 23,
  `explore_window` 4, `embedding_cache` 1) are now graded logger calls — 37 `debug`, 2 `info`, 14 `warning`,
  4 `error`. Every message expression is byte-identical (the applier proved it per site); only the sink and
  the level changed. Grading was done per-site and then adversarially audited from two directions
  (under-grading / over-grading); the under-grading pass found one real defect — `[session] display restore
  skipped` was graded cosmetic, but its `try` guards the **sole** restore of `subtract_background`, a Raman
  analysis flag, behind ~34 throwing widget calls. Raised to `warning`.
  Two hazards a naive mass-rewrite would have shipped, both caught and fixed: `_t_mark` is called at module
  level *before* `_logger` is bound (a `NameError` reachable only with `RAMAN_STARTUP_TIMING=1`, so no test
  would ever have seen it); and `debug` messages emit **nothing** at the default root level, so 37
  diagnostics would have vanished from `app_log.txt` with no way back — hence the new `RAMAN_LOG_LEVEL`
  override. Guards: `test_no_bare_prints.py` (0 prints on the GUI path; a ratchet on dual-use modules;
  11 data/science diagnostics pinned at `warning`), all three classes mutation-proved.
  **REMAINS:** 90 library-path prints in the dual-use pipeline modules (`cells` 18, `register_landmarks` 14,
  `stitch_montage` 13, `preprocess` 9, `targeted_acquisition` 9, `segment_mosaic` 8, ratcheted so they
  cannot grow). These need per-site care, not a sweep: `preprocess._process_one` may run in a multiprocessing
  worker where the parent's logging config does not propagate, and `segment_mosaic.prog` /
  `stitch_montage.prog` are progress callbacks whose stdout IS the user interface. Prints inside
  `if __name__ == "__main__":` blocks stay — there, stdout is the contract.

- [x] **Extract inline science out of the UI closures into pure, Qt-free functions + unit-test them.**
  *(L · high)* *(2026-07-09)* The P0-3 **risk** — cell-selection science untested inside Qt closures — is
  closed: the polygon lasso + FL-threshold split now live in a pure, tested `gating.py`
  (`select_in_polygon` / `threshold_split`, 9 tests), delegated from `explore_window` with call sites
  unchanged. The other listed targets were already pure: clustering/PCA in the shared Results/Explore
  builders; exclusion→ingest at the `analysis_ingest` choke-point (`excluded_ids`, tested). **Band-export
  selection** (`_gated_cells_for_banding`) was checked and is NOT inline science — every scientific piece
  it uses is already pure (`fl_channels.resolve_gates`/`cap_gate_targets`, `landmarks.cells_inside_hull`,
  `registration.apply_similarity`); the closure is orchestration glue, so it belongs to the B2
  decomposition (closure→method), not P0-3. The P0-3 risk (untested science in closures) is fully closed.
- [ ] **Commit a tiny synthetic session fixture (a few cells, downsampled images) + wire `RAMAN_GUI_GOLDEN`
  into CI; add 2–3 interaction scenarios pinning downstream values.** *(M · high)* e.g. gate slider →
  selection count; segment → exclude → ingest count. Today the safety net runs only on Herb's machine.

### P1 — responsiveness + decomposition beachheads

- [ ] **Move `permutation_test` + PCA + sensitivity onto the `run_in_thread`/`qt_worker` pattern with
  progress + cancel; vectorize the null in blocks.** *(M · high)* A Group-Stats click currently fires 2–3
  full tests on the UI thread. Replace the 10k-iteration Python loop with a `(block, n_cells)` label matrix.
- [ ] **Convert the largest self-contained closures to real methods on the controller class.** *(XL · high)*
  Start with `_run_cellpose_setup` (~467 L), `_save_session` (~275 L), `_on_run` (~371 L): promote shared
  closure locals to instance attributes, delegate serialization to `session_io` and masks to segmentation,
  keep only layer wiring inline. Do it behind the golden harness, cluster by cluster.
- [ ] **Make `X` float32 at the ingest boundary; fix the full-image float64 centroid-weight allocation.**
  *(S · high)* Replace `np.ones(labels.shape)` (in `analysis_ingest` + `explore_window`) with a
  bincount/regionprops centroid; batch per-point preprocessing into one `transform()` over a concatenated
  `(sumK, n_wn)` array.

### P2 — scaling foundation *(don't repeat the god-file)*

- [ ] **Migrate the `RamanDataset` endpoint to `anndata.AnnData`; persist sessions as ZARR (decided —
  not HDF5).** *(XL · transformative)* `X`=preprocessed, `layers['raw']`, `var`=wavenumbers,
  `obs`=ids/xs/ys/area/gate, `obsm['X_umap','X_pca']`, `uns`=provenance. Keep `from_art`/`as_art` as the
  adapter during migration. Then 10× cells is a backing-store swap, not a rewrite.
  **Store choice settled (Herb, 2026-07-10): zarr.** Zarr chunks historically meant a directory of many
  small files — a leaky abstraction for a "session file", since users don't want a folder pretending to be
  a document. **Zarr v3 sharding** packs chunks together and fixes most of that; a **zip store** gives a
  single file outright. In exchange you get what HDF5 is bad at: **chunk-level incremental writes** (an
  autosave rewrites only what changed — decisive given how often sessions are saved), **crash resilience**
  (a bad chunk needn't kill the store), **safe concurrent writes from background workers** (this app decodes
  and fits on worker threads), and no HDF5-style deleted-space bloat. Do not re-open the `.h5ad` question.
  **This is also the real answer to the session-format question** (2026-07-10 audit): a zip cannot be read
  in place, so opening the 1.65 GB session means extracting ~1.6 GB to disk to decode, and saving means
  reading it all back to re-embed the original bytes. The scratch-directory machinery, the `delete=False`
  extracts and their lifetime rules, and the re-read-on-save coupling are ALL consequences of that one
  container choice. A chunked mmap-able store deletes the whole category: mmap the BF instead of extracting
  it, open a session without decoding a 1.19 GB FL stack nobody looked at, real incremental writes (which
  also subsume the hand-rolled copy-forward writer). Preserve what the current writer gets right —
  copy-forward by content hash, `STORED` for already-compressed binaries, verified `.tmp` + atomic replace
  so a bad save cannot destroy the previous session.
- [ ] **Store per-point spectra as one contiguous `(P, n_wn)` float32 array + an int row→cell index
  (CSR-style), with a thin dict-view accessor for legacy call sites.** *(L · high)*
- [ ] **Parallelize the per-row arPLS baseline/despike with joblib (already a dependency); vectorize the
  despike modified-z across the full matrix.** *(M · medium)*
- [ ] **Add `pyproject.toml`; make `src/` a real installable package (`__init__.py`, intra-package
  imports); drop the `sys.path` shim; pin resolved numpy/scipy/sklearn/pybaselines/umap versions in every
  provenance stamp.** *(M · medium)*

### P3 — debt burn-down + hardening

- [ ] **Treat `AppState._extra` as a burn-down list.** *(L · medium)* Migrate landmarks/stitch/FL-runtime/
  display scalars into typed sub-objects; convert their call sites off string keys.
- [ ] **Replace the ops-dict registries (8–12 by-reference injected mutables) with small typed protocol
  objects per capability; make absent producers raise/log instead of silently no-op.** *(L · medium)*
- [ ] **Add a landmark/subsample path for UMAP/t-SNE + scatter decimation above ~50k points.** *(M · medium)*
  *(Was: "fingerprint the full spectra array; evict stale fingerprints" — both of those landed 2026-07-10,
  see the P0 item above; the fingerprint turned out to be a stale-figure bug, not an imprecision. The
  perf/scale half below is untouched, so this box stays open.)*
- [ ] **Move the exclusions audit log into the session scratch dir.** *(S · low)* It currently lives at
  `%TEMP%/raman_explorer_exclusions_log_<pid>.csv` — outside the session, per-process, never deleted (the
  same family as the 337 GB extract leak fixed 2026-07-10). It should die with the session that owns it.
- [ ] **Record provenance in the session manifest: app version / git commit, and the preprocessing params
  that produced the bundled `band_results.npz`.** *(S · high for the paper)* The manifest today has `app`,
  `created`, `schema_version` — nothing that says *which build* and *which preprocessing* produced the
  spectra in the bundle. This is the gap that matters when writing the methods section.
- [x] **Make the Results PCA bit-reproducible.** *(S · medium)* **DONE 2026-07-10.** `PCA(n_components=...)`
  was built with **no `random_state`** at both call sites (`results_snapshot.py`, `napari_explorer.py`), and
  the module docstring falsely claimed the snapshot was "deterministic (PCA + KMeans `random_state=42`)" —
  only KMeans was seeded. At the shapes this app produces sklearn's `svd_solver='auto'` picks the
  **randomized** solver, which drew from the global RNG, so identical code on identical input moved PC1/PC2
  by up to 6.2e-15, and `cluster_kmeans3` — a per-cell label exported to `results.csv` — is derived from
  those coordinates. Both sites now pass `random_state=42`, folded into a `_SEED` constant, and the
  docstring is corrected. Proved by construction: on a matrix large enough to select the randomized solver
  (asserted by a guard-the-guard test), an unseeded PCA diverges across runs while the seeded snapshot is
  bit-identical across 10 reruns for both `pca` and `cluster_kmeans3`; mutation-tested (remove the seed →
  red). Full suite + golden green; the golden's pinned `cluster_kmeans3` sha was unchanged by seeding (on
  this dataset `random_state=None` happened to land on the same labels — luck, which is exactly what seeding
  removes). **Residual, unchanged and now documented in the code, not a checklist promise:** the last ~1e-15
  is BLAS reduction order, so the result is *reproducible on a given machine* but a bit-*exact* result across
  machines would also need a pinned thread count. That is a deployment concern, not a seeding one; the
  scientific artifact (the labels, the scatter shape) is reproducible.
  *(Landed alongside: the three `except: pass` blocks in `compute_snapshot` that silently dropped PCA,
  KMeans, or the band columns from the snapshot are now `warning`s — a failed embedding no longer removes an
  exported column without a word. Structural note for later: the shared Explore/Results clustering that ALSO
  reads these coords was seeded here too.)*
- [ ] **Guard the nucleus-coverage handoff, and make nucleus segmentation reproducible on demand.**
  *(S · medium)* Found by dual review, 2026-07-10. `nucleus_cell_status` drives *"exclude cells with no
  nucleus"* — which removes cells from ALL downstream analysis — and underpins the paired
  nuclear-vs-cytoplasm Raman test. `coverage_two_pass` itself is unit-tested on a synthetic prob-map
  (`test_nucleus_seg.py:134,153`), but **nothing pins that `_on_segment_nuclei` passes the right labels /
  cell ids / thresholds into it**, and the no-cells fallback `_mask = _prob >= 0.5`
  (`targeting_window.py:2858`) has no test. Separately, `nucleus_seg.segment_nuclei_prob` sets no
  `manual_seed`, no `use_deterministic_algorithms`, no `cudnn.deterministic`, and picks
  `cuda if available else cpu` — on CPU the eval-mode forward is already bit-deterministic, so a
  reproducible re-run is achievable by forcing the device; adding the flags would make it so on GPU too,
  and would let this path get the same before/after proof the save and readouts paths have.
- [~] **The coverage / cell-fill / exclusion-overlay path is exercised by no golden.** *(S · low)* Found
  2026-07-10 while converting its leaves (B2.24). The real session bundle carries **no `scan.csv`**
  (`manifest["scan"]` is null), so `_refresh_cov_counts`, `_render_cell_fills`, `_show_coverage_image` and
  `_rerender_coverage` never run under the golden — the `(no scan loaded)` text in
  `gui_golden/targeting_setup.tree.txt` is the QLabel's *constructor default*, not evidence the code ran.
  The pure fill maths has unit tests (`test_cell_fill.py`); the GUI wiring has none.
  **PARTIALLY DONE 2026-07-10 — the `coverage` GUI-golden scenario now drives the real "Load Raman scan
  file…" button with the band-09 fixture, so `_apply_scan_from_path` → `_show_coverage_image` /
  `_render_cell_fills` / `_refresh_cov_counts` run for real and the tally is pinned (blessed:
  `Measured: 10/10 (100%)`, `Segmented, not targeted: 5267`); mutation-proven the golden guards the value.**
  Left `[~]`: `_rerender_coverage` (the "Excluded cells" toggle rebuild of the fills) is still not exercised
  — extend the scenario to toggle that checkbox after the scan load to close it fully.
- [x] **Add `data/targeting/fixtures/`: one real WITec band-result export + one real `scan.csv`.**
  *(S · high leverage)* **DONE 2026-07-10 — Herb provided the real band-09 export + point list from
  Save_Session_21.** Committed (force-added past the `data/` gitignore) a faithful 10-cell SUBSET —
  `band_09_result.csv` (the per-point spectra export; serves as both the band-result read by
  `_load_band_result` and the "scan" whose header `_apply_scan_from_path` reads) and
  `point_list_band_09.csv` (the `point_list_path`). Real values, only whole cell-columns dropped for size
  (18 MB → 663 KB); NOT synthesized. `src/test_band_fixture.py` (6 tests) proves the real reader parses it to
  a 532 nm Raman-shift axis and `merge_band_results` groups the 37 points into the 10 real cells with correct
  per-cell means + first-wins seed accumulation — real-data coverage of the exact functions
  `_load_band_result` calls (previously only tiny synthetic arrays were tested). This UNBLOCKS the follow-up
  items: the `_load_band_result` / `_apply_scan_from_path` before/after proofs and the coverage-overlay golden.
- [ ] **The transform / acquisition guards are opt-in, not continuous.** *(S · medium)* Raised by dual
  review 2026-07-10. Every guard that would catch a science-affecting mis-binding — the `Fit RMS` and
  `532 nm spot` tree-golden strings, `transform_sig` (the session transform applied to 4 fixed points), and
  the hashed WITec point-list coordinates in `export_gated`/`run_pipeline`/`export_bands` — lives in
  `test_gui_golden.py`, which **skips unless `RAMAN_GUI_GOLDEN=1`** (`test_gui_golden.py:41-45`). The fast
  `pytest src` suite that every commit cites does not exercise them. A future contributor running only the
  fast suite would not see a transform regression. Fix: a tiny synthetic-session fixture so a subset of the
  golden can run headless in CI (this is the same fixture the P1 item below asks for).
- [ ] **The image golden cannot see an FL-only display-level error.** *(S · low — display only)* Measured
  2026-07-10 (B2.33) rather than assumed: injecting a 10% error into `_levels_for`'s return **for the FL
  layer only** leaves BOTH the image and tree goldens green. The FL layer renders at 38% opacity, so the
  difference stays under `TOL_MEAN = 1.0` (mean abs pixel diff). BF levels ARE guarded — the same error on
  the BF path fails the image golden. **No scientific consequence:** FL readouts are computed by
  `_on_compute_readouts` from the raw plane (`stack[idx]`), never from display levels. Fix if desired by
  pinning `_levels_for("bf")` / `_levels_for("fl")` directly, or by capturing the FL layer at full opacity.
  Also note the fixture session has `bc = {'bf': [0,0], 'fl': [-30,73]}`, so the brightness/contrast response
  curve is exercised for FL only.
- [ ] **The image golden cannot see a small LOCALIZED change.** *(S · medium — qualifies many coverage
  claims)* Measured 2026-07-10 (B2.36), not assumed: drawing the scale bar 10% too long passes both the
  image and tree goldens. Its tolerances are global — `TOL_MEAN = 1.0` averages the absolute pixel
  difference over the whole panel, and `TOL_FRAC_GT25 = 0.001` permits ~0.1% of pixels to differ strongly.
  A 6-px-thick bar lengthened by ~14 px changes ~84 pixels, far under both. **So "the image golden guards
  it" is only true for changes that move a LARGE fraction of the panel** (a view flip, a BF level shift —
  both of which *were* caught). Localized overlays — scale bar, small markers, a single cell outline — are
  not. The scale bar's *maths* is unit-tested (`test_scale_bar.py::test_bar_length_px`); its *drawing* is
  not. Fix by adding a per-overlay JSON fingerprint (as `zoom_lod` does for ImageItems), or a tighter
  region-of-interest comparison.
- [ ] **Add a mypy/pyright gate scoped to the pure-logic modules first** *(L · medium)* — 17% return-annotation
  coverage overall, 0% in the UI modules; expand as closures become annotated named functions.

---

## Scaling with grace — the "don't repeat the mistake" answer

The god-functions regrew for one reason: **compute is entangled with widget code.** Three moves, in order,
prevent a fourth:

1. **Push all science out of the view.** Every KMeans/PCA/preprocess/permutation call lives in a pure,
   Qt-free module, invoked from thin signal/slot code. If a window can't compute, it can't grow into a god-method.
2. **Adopt the field-standard data model.** AnnData behind the existing seam + zarr/h5ad backed mode, with
   `validate()` enforced at construction. When cells grow 10–100×, swap the backing store, not the analysis code.
3. **Decompose for real, then instrument the discipline.** Closure bodies → methods; shared locals →
   instance attributes; cluster by cluster behind the golden.

**Track two numbers as CI regression metrics** so neither the stringly-typed dict nor the mega-function can
quietly return:
- the `art[` / `_state[` string-key subscript count (**~528 today** → should trend down), and
- the longest-function length in `src/` (the god-methods → should trend down).

A red build on either is the guardrail the first refactor didn't have.

---

## Add features now, or not?

**Fix P0 first** (enforce `validate()` + adopt logging) before anything that touches spectra, gating,
segmentation, or ingest — on those paths a new feature can produce confidently-wrong significant
wavenumbers with no error and no log, the worst failure mode for this app and squarely against
"robust over fast." A feature that lives entirely inside an already-tested pure module (a new statistic,
a new plot over existing `art`) is safe to add today. Anything that edits one of the three god-functions
should wait for the P0 net — the byte-identity proofs from the refactor give **zero** protection against
new edits.

---

## Progress log (append-only — newest first)

- 2026-07-20 — **Shape clustering phase 2: the Shape Clusters tab.** New Results sub-tab
  (`analysis/shape_clusters_panel.py`, 24 tests) wired via ONE delegator in the existing
  `_make_analysis_panel_controller` factory, so `main()` grew by zero lines and `MAX_FN_LINES`
  stays at 793. Appended LAST deliberately: `_results_tab_state["top"]` is a raw index with no
  index→label mapping, so a mid-order insert would silently change which tab the last-open-tab
  restore reopens. It is also the one tab NOT gated on the no-Raman guard — shape classes come from
  outlines, which is what phase 0c restructured `build()` to permit. Reuses the phase-0 extracted
  `embedding_scatter.scatter_widget` for the Results selection spine rather than duplicating it,
  and `sample_pts_cache.seg_signature` for the staleness key rather than adding a second geometry
  hash. Full fast suite 1963 green; boot check green.

- 2026-07-20 — **Shape clustering phases 0-1: three no-behaviour-change extractions, then a pure
  analysis layer.** `MAX_FN_LINES` 827 → **793**, a pure ratchet with no code moved: the baseline had
  gone stale after the `_build_*_widget` delegator family was lifted into the module-level
  `_make_analysis_panel_controller`, and was never lowered to match. Next binding constraint is
  `targeting_window.open()` at 742, so `main()` must shed ~51 more lines before it falls again. The
  planning document called for a new `panel_builders.py` to buy headroom for a new analysis tab; that
  was **obsolete on arrival** — the extraction it asked for had already happened, and moving an
  already-module-level function to a new file would not change `main()`'s length. Skipped as churn,
  and the new tab's delegator goes into the controller factory, costing `main()` zero lines.
  `_ClusteringPanel._embedding_widget` → `analysis/embedding_scatter.scatter_widget` (body
  byte-identical, 102 non-blank lines compared; four static proofs) so a second panel can reuse the
  Results `ctx.scatters` selection spine without subclassing the clustering panel.
  `AnalysisPanel.build()` no longer short-circuits before the `QTabWidget` exists — a deliberate
  contract change, since the old bare-placeholder return would have blocked a spectra-free tab in
  exactly its primary use case (a segmented well with no band results yet). Three new pure modules
  (`imaging/shape_descriptors.py`, `analysis/shape_clustering.py`, `analysis/shape_confounds.py`),
  117 tests, all Qt-free — asserted, since the whole compute runs inside one `qt_worker` task. Full
  fast suite green. Note for whoever touches the metrics guard next: a comment-only edit inside a
  length-gated function has tripped it before, so re-run `test_codebase_metrics` after any edit there.

- 2026-07-13 — **Panel CLASS-WRAP: the two last closure-heavy panel builders → controller classes (the "design
  call" from the 2026-07-11 note below, now MADE = controller-class wrap).** `build_clustering_widget` (553 L,
  9 closures) → `_ClusteringPanel` (commit 856d7ac); `build_ask_widget` (790 L, 10 closures) → `_AskPanel`
  (commit edda112). Behavior-preserving: each closure → `def _X(self, …)` with a BYTE-FOR-BYTE original body
  preceded by a capture-binding preamble (`X = self.X` per free var); deps stored on self in `__init__`; ask's
  ~24 captured assembly-locals (widgets + local imports `_gsx`/`QApplication` + the shared `_last` dict) stored
  on self at their creation site inside `_build`; each `build_X` is now a thin factory `return _Class(ctx,
  **deps).root` so the caller / main() delegator / AnalysisPanel injection are byte-unchanged. New tool
  `tools/refactor/classwrap.py` (3rd refactor tool; capture-binding-preamble strategy for module-fn→class,
  complementing convert_closure's rewrite-in-body for the god-methods) with a `--verify` that proves method
  bodies byte-identical + the `_build` +4 reindent structurally exact. `MAX_FN_LINES` unchanged at 929 (main()
  is still the global longest fn; clustering 553→~160 and ask 790→~207 (longest method now `_build`) are both below it). No science path
  touched (compute already lives in the pure `group_stats`/`correlation` modules) → no RESEARCH_NOTEBOOK entry.
  Verified: byte-identity (19 methods); dangling + metrics guards; offscreen end-to-end build of both panels
  (proves self-store ORDERING, a gap byte-identity + the dangling guard cannot cover); fast suite 1071×2; a
  5-lens adversarial workflow (0 findings — it independently validated `_last` object identity, injected-dep
  reference-sharing, init ordering, and the factory-returns-`.root` INSTANCE-LIFETIME anchoring that keeps the
  controller's bound-method signal handlers alive). GUI golden run as the real-data gate.

- 2026-07-11 — **FIX (state/UX-integrity, PI-approved): stale fit after a landmark reset — task_48230369 CLOSED.**
  `_refresh_fit_accuracy` now `pop`s `_fit_worst_px` + `um_per_px` in its <3-complete-landmarks early return, so
  after "Clear all" landmarks the registration error-circle can't draw from the DELETED fit (the existing
  `_toggle_err_circle` "no fit yet" guard fires) and the Explore Cell-Area axis / laser-spot don't reuse a stale
  µm/px calibration. `_fit_worst_px` is popped; `um_per_px` is SET to None (it's a ROUTED AppState field that can't
  be popped — the golden caught the initial pop() attempt, and the unit test was hardened to the real AppState to
  catch it without the golden). Subscript ceiling 421→422 (deliberate, the `um_per_px = None` assignment). New test
  with distinct sentinels on the real AppState. Full record in RESEARCH_NOTEBOOK.md. Full suite + golden.

- 2026-07-11 — **Sticky-exclusion fix — dual-review follow-up (2 confirmed MINORs + 1 test NIT, all fixed).** The
  review confirmed NO data-integrity hole; the three refinements: (1) moved the `restored_no_nucleus` audit INTO
  `_recompute_spatial_gates` (uniform provenance across all ~9 freeing call sites, closing the re-seg audit gap);
  (2) the nucleus re-segmentation handler now calls `_recompute_spatial_gates()` (a re-nucleated cell re-enters +
  is audited immediately); (3) `_resync_after_nuc_edit` now calls `_show_mosaic_cells()` (re-included cell reappears
  in the overlay). New composition test pins that a re-annotated cell STILL inside an exclude-region stays excluded
  (region), mutation-proved. Subscripts flat (421). Full suite + golden.

- 2026-07-11 — **FIX (data-integrity, PI-approved): sticky-exclusion reverse-order — task_68617e91 CLOSED.** The
  dual-review-found silent data-loss bug (exclude-no-nucleus → then hand-draw a nucleus left the cell excluded and
  dropped from acquisition + all analysis) is fixed. `_recompute_spatial_gates` now makes the `no_nucleus`
  exclusion CONDITIONAL on the live `nucleus_cell_status` (positive nucleus evidence voids it; manual click-excludes
  untouched; re-inclusion routed through the gate recompute so region/include gates still apply), and
  `_resync_after_nuc_edit` re-derives the gates + mirrors the manual-exclude propagation + audits each freed cell
  (`restored_no_nucleus`). Reverse-order regression test added; BOTH halves mutation-proved load-bearing; forward-
  order test still green. Full record + methodological decisions in RESEARCH_NOTEBOOK.md (scientific-behavior
  change). CI (new GitHub Actions fast-suite, commit a7d0f02) is green. Full suite + golden.

- 2026-07-11 — **B4.1: `napari_explorer.main()` decomposition BEGUN — lifted `_color_for_cid` +
  `_silhouette_indicator_html` to module scope + 12 tests. FIRST time `MAX_FN_LINES` falls since B2.46.** New
  series (B4) for the largest remaining god-method, `main()` (3,292 lines). Unlike `targeting_window.open()` /
  `explore_window.ExploreWindow.open()`, `main()` is a **top-level function**, not a class method — so the
  `closure→self.method` tool does not apply. Strategy for the pure leaves (mirrors how Phase B itself started at
  B2.0): closures that `symtable` proves capture ZERO free variables move to module scope with call sites
  unchanged (Python resolves the same name), and become directly unit-testable. Both lifted helpers are pure
  (`_color_for_cid` reads only its `ctx` arg; `_silhouette_indicator_html` only its `score` arg + module-global
  `np`). Extraction done by a scripted move with an **AST body-identity proof modulo docstring whitespace**
  (dedenting a nested fn shifts docstring indentation — behaviour-neutral; proven by comparing non-docstring AST +
  `inspect.cleandoc`'d docstrings). 12 characterization tests (new `test_napari_explorer_helpers.py`, mirroring
  `test_targeting_window_helpers.py`) pinning the Kaufman-&-Rousseeuw silhouette thresholds (strict `>`) + the
  group/selection color priority; 2 mutations proved (silhouette `>0.7`→`>=0.7` reddens the boundary test; group-A
  color alpha 200→201 reddens the color test). The GUI golden boots the real `main()` (`gui_capture.py` →
  `napari_explorer.main()` with `napari.run()` patched), so this is body-identity + full suite + full golden.
  **main() 3,292→3,254** (guard count 3,294→3,256); `MAX_FN_LINES` ratcheted 3,294→3,256 — the first drop since
  main() overtook open() at B2.46. Suite 961→973; golden 31. **Open fork (flagged, not yet decided):** the
  ENTANGLED panel-builders (`_build_ask_widget` 816 L, `_build_group_stats_widget` 421 L, …) capture the viewer +
  many locals + each other; those need either a controller-class wrap (tooling-supported, consistent with the other
  2 god-methods) or extraction into helper modules — a design call to make before tackling them.
  *(RESOLVED 2026-07-13: first extracted to modules [E13-B], then the two closure-heavy ones class-wrapped —
  controller-class wrap chosen. See the 2026-07-13 top entry.)*

- 2026-07-11 — **B2.136: `_on_laser_obj_changed` (objective picker → NA field + laser-spot refresh) → method +
  2 tests.** Selecting an objective copies its preset NA (`self._laser_obj_combo.currentData()`) into the `na_edit`
  field (2-decimal format, signals blocked around the write so the edit doesn't re-fire), then refreshes the laser
  label + spot circle (Airy-disk diameter 1.22·λ/NA); a None currentData skips the field write but still refreshes.
  One genuine NEW promotion (`self._laser_obj_combo = laser_obj_combo` @creation; `na_edit` was already
  `self._na_edit`, a rewrite) + Python `convert()` API. `[body-identity PROVED]`; 1 by-value call site rewired
  (inside the `lambda *_: self._on_laser_obj_changed()`). 2 tests exercising the promotion (NA-present → formatted
  `setText("1.23")` + blockSignals(True/False); None → no setText, still refreshes); 3 mutations proved (drop
  `:.2f` → format assertion reddens; drop `_update_laser_circle()` → both redden; invert the None-guard → both
  redden). The conversion only COPIES a preset NA — the spot-size computation is unchanged in the already-tested
  `_update_laser_circle` → body-identity + full suite + full golden. open() 1,700→1,693 (−7); subscripts flat (392).
  Suite 959→961; golden 31.

- 2026-07-11 — **B2.135: whitespace consistency (B2.133+B2.134 dual-review NIT).** The batch review was essentially
  clean (both personas confirmed the conversions faithful; data-scientist confirmed scale_bar values are cosmetic —
  calibration is the separate `_pxsz_spin`, not `length_um` — and that `_on_open_bf`'s `if path:` is the SOLE guard
  against feeding `""` to `_load_bf_async`). Sole finding: one blank line before `def _on_open_bf` where the cluster
  uses two. Fixed for in-file consistency. **Proved AST-identical to HEAD** (only byte diff is one blank line) →
  behaviour provably unchanged → golden provably unaffected → suite-only. Suite 959; golden 31 (unchanged).

- 2026-07-11 — **B2.134: `_on_open_bf` (the "Open BF" file-dialog handler) → method + 2 tests.** Opens a
  `QFileDialog` for the BF mosaic; a chosen path → `self._load_bf_async(path)`; a cancelled dialog (empty path) is a
  no-op via the `if path:` guard. Conversion used the Python `convert()` API (not CLI) for its two seams:
  `central`→`self._central` (already an attr @6098, a rewrite not a promotion) and an in-method
  `from qtpy.QtWidgets import QFileDialog` (the exact pattern at 5 other sites); no `_state`. `[body-identity
  PROVED]`; 1 by-value `.connect(...)` rewired. 2 tests (chosen-file → `_load_bf_async("/x/bf.tif")`; cancel →
  no load) modelled on the `_on_load_fl` twin; 2 mutations proved (invert `if path:` → both redden; `if True:`
  always-load → only the cancel test reddens, isolating it). open() 1,708→1,700 (−8, crosses under 1,700);
  subscripts flat (392). Suite 957→959; golden 31.

- 2026-07-11 — **B2.133: scale-bar display controls (`_on_sb_vis` / `_on_sb_len` / `_on_sb_thick` / `_on_sb_font`)
  → 4 methods, converted as ONE cluster + 1 table-driven test.** Four structurally-identical display-only setters,
  each writing one key of `_state["scale_bar"]` with its cast (`bool`/`float`/`int`/`int`) then
  `self._refresh_scale_bar()`. All pure leaves (closure-deps=[], 0 promotions); only the `_state`→`self._state`
  seam; each `[body-identity PROVED]`; 4 by-value `.connect(...)` call sites rewired. **Expert call:** converted as
  one increment (not 4) — identical trivial display-only setters, each independently body-identity-proved, so
  splitting would quadruple gate cost for zero added safety (contrast the mode-toggle cluster B2.110–115, which had
  distinct per-handler promotions/teardown → one-per-increment). 1 table-driven test pinning per handler: right
  key, the cast (inputs chosen to change under it — `1→True`, `5→5.0`, `3.9→3`, `12.9→12`), other-keys-untouched,
  and refresh. 4 mutations proved RED (wrong-key, dropped float cast, dropped bool cast, dropped refresh).
  Display-only overlay → body-identity + full suite + full golden. open() 1,723→1,708 (−15); subscripts flat (392).
  Suite 956→957; golden 31.

- 2026-07-11 — **B2.132: review-hardening (test-only) — B2.130+B2.131 batch dual review, 2 confirmed NITs fixed.**
  Adversarial-verify confirmed 2 test-coverage NITs (refuted 2). Fixed: `_clear_blanks`' `self._log("Cleared blank
  spots.")` is now asserted (`assert_called_once_with`); both clear tests now pin CROSS-INDEPENDENCE (each seeds the
  sibling family's keys and asserts the clear leaves them untouched). Also corrected a doc inaccuracy (button label
  is "Clear all", not "Reset corners"). 3 mutations proved RED (drop `_log`; cross-contaminate each handler).
  `src/raman/targeting/targeting_window.py` byte-identical to HEAD → golden provably unchanged → suite-only. A refuted-but-real
  PRE-EXISTING data-integrity finding (stale `_fit_worst_px`/`um_per_px` after a landmark reset → error-circle drawn
  from a deleted fit) flagged to Herb (task_48230369), out of refactor scope. Suite 956; golden 31 (unchanged).

- 2026-07-11 — **B2.131: `_clear_all_landmarks` (the "Reset corners" button handler) → method + 1 test.** Pure leaf
  (closure-deps=[], 0 promotions), twin of B2.130: empties `_state["landmarks"]` + clears
  `_state["active_landmark"]`, then rebuilds the landmark table, redraws corners, and refreshes the fit-accuracy
  readout. Only the `_state`→`self._state` seam; `[body-identity PROVED]`; 1 by-value call site rewired
  (`btn_reset_corners.clicked.connect(self._clear_all_landmarks)`). 1 test with distinct seed values (a populated
  landmark, active=3) pinning both-cleared + the three refreshers; 2 mutations proved (line-targeted past twin
  anchors: neutralize the `active_landmark` clear → that assertion reddens; drop `_refresh_fit_accuracy()` → the
  fit-accuracy assertion reddens). Landmarks drive the stage↔pixel affine, so the fit refresh is load-bearing (no
  stale accuracy after a reset). open() 1,728→1,723 (−5); subscripts flat. Suite 955→956; golden 31.

- 2026-07-11 — **B2.130: `_clear_blanks` (the "Clear blanks" button handler) → method + 1 test.** Pure leaf
  (closure-deps=[], 0 promotions): empties both blank lists (`_state["blank_px"]`, `_state["blank_ids"]`) while
  keeping `blank_seq` monotonic, then refreshes the overlay + count label. Only the `_state`→`self._state` seam;
  `[body-identity PROVED]`; 1 by-value call site rewired (`btn_clear_blanks.clicked.connect(self._clear_blanks)`).
  1 test with distinct seed values (2 px, ids `[7, 9]`, seq 3) pinning both-lists-cleared AND sequence-not-reset;
  2 mutations proved (delete the `blank_ids` clear → blank_ids assertion reddens; inject a `blank_seq = 0` reset →
  monotonic assertion reddens). open() 1,734→1,728 (−6); subscripts flat. Suite 954→955; golden 31.

- 2026-07-11 — **B2.129: `_click_include_poly` (draw the include-region polygon) → method + 2 tests. Click-dispatcher
  family COMPLETE (all 7).** Twin of `_click_region_poly` for INCLUDE gates: double-click commits the include
  polygon (`_commit_include_polygon`); single click appends a vertex + redraws. All-rewrites
  (`plot`→`self._plot`, `_region_inprog`→`self._region_inprog` both already attrs), 0 promotions. `[body-identity
  PROVED]`; 1 by-value call site rewired (the `.register("include_poly", …)` dispatcher entry). 2 tests (commit the
  INCLUDE polygon on double — verified NOT the region one; append-vertex on single), 2 mutations proved (invert
  double → both redden; swap x/y in the append → single-click test reddens). open() 1,742→1,734 (−8); subscripts
  flat. Suite 952→954; golden 31. **All 7 `CanvasClickDispatcher` handlers now converted (grep-verified).**

- 2026-07-11 — **B2.128: `_click_region_poly` (draw the exclude-region polygon) → method + 2 tests.** Polygon draw
  click handler: double-click COMMITS the polygon (`_commit_region_polygon`, which re-gates cells → data-integrity);
  a single click appends `[x, y]` to `self._region_inprog["verts"]` + redraws. All-rewrites (`plot`→`self._plot`,
  `_region_inprog`→`self._region_inprog` both already attrs), 0 promotions. `[body-identity PROVED]`; 1 by-value call
  site rewired (the `.register("region_poly", …)` dispatcher entry). 2 tests (commit-on-double; append-vertex-on-
  single), 2 mutations proved (invert double → both redden; swap x/y in the append → single-click test reddens).
  open() 1,750→1,742 (−8); subscripts flat. Suite 950→952; golden 31. (6 of 7 dispatcher handlers now converted;
  `_click_include_poly` remains.)

- 2026-07-11 — **DUAL REVIEW of the B2.126–B2.127 batch (`2578a56..HEAD`, review workflow) — CLEAN, no fixes.** Both
  personas confirmed the two `_click_exclude` twins byte-identical to their closures (the `plot`→`self._plot` seam
  is an IDENTITY — `plot = PlotWidget(); self._plot = plot` bind the same object), calling the CORRECT non-swapped
  targets (`_place_or_remove_blank` for blank, `_handle_band_click` for band), forwarding exact (x, y) order (distinct
  5.0/6.0 probes catch a transpose), ignoring double-clicks, and NOT cross-wired (the dispatcher predicates read
  `blank_pick_mode`/`band_click_mode` correctly; a blank click can't run the band handler). Senior-dev's one
  out-of-scope note (pre-existing across ALL handlers): the unit tests exercise the methods directly with a mock
  self, not the dispatcher `.register()` wiring, so a hypothetical swap of two register lines wouldn't be
  unit-caught — but the wiring is correct by inspection + the golden renders the panel. No action. Docs-only.
  Synthesis in `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.127: `_click_band` (route a BF click to the band handler) → method + 2 tests. Click-dispatcher
  family COMPLETE.** Third twin of `_click_exclude`/`_click_blank`: ignores double-clicks; a single click maps to
  view coords and calls `_handle_band_click(x, y)` (B2.94, highlights the band). All-rewrites (`plot`→`self._plot`
  already an attr), 0 promotions, no `_state`. `[body-identity PROVED]`; 1 by-value call site rewired (the
  `.register("band", …)` dispatcher entry). 2 tests, 2 mutations proved (invert double guard → both redden; swap
  x/y → single-click test reddens). open() 1,756→1,750 (−6); subscripts flat. Suite 948→950; golden 31. **5 of the
  7 CanvasClickDispatcher handlers now converted (cell_edit/nucleus_edit/exclude/blank/band); `_click_region_poly`
  + `_click_include_poly` remain (verified — still closures).**

- 2026-07-11 — **B2.126: `_click_blank` (place/remove a blank point at a BF click) → method + 2 tests.** Twin of
  B2.125 `_click_exclude`: ignores double-clicks; a single click maps to view coords and calls
  `_place_or_remove_blank(x, y)` (blanks are background-reference acquisition targets). All-rewrites
  (`plot`→`self._plot` already an attr), 0 promotions, no `_state`. `[body-identity PROVED]`; 1 by-value call site
  rewired (the `.register("blank", …)` dispatcher entry). 2 tests, 2 mutations proved (invert double guard → both
  redden; swap x/y → single-click test reddens). open() 1,762→1,756 (−6); subscripts flat. Suite 946→948; golden 31.

- 2026-07-11 — **DUAL REVIEW of the B2.124–B2.125 batch (`d696de0..HEAD`, review workflow) — CORRECTNESS CLEAN; 1
  confirmed ordering NIT FIXED.** Both personas confirmed. Data-scientist: B2.125 forwards the EXACT mapped (x, y)
  to `_toggle_cell_exclusion` with no swap/offset/scaling (distinct 5.0/6.0 test coords catch a swap), double-clicks
  are ignored (can't toggle the wrong cell), and the handler has no side effect beyond that method → the conversion
  cannot alter which cell is excluded; B2.124 reads the visibility flag (not membership). Senior-dev: the
  `self._chk_excl` promotion is assigned before any resyncer fires (`_ld_resyncers` iterated only by
  `_resync_layer_panel` on restore); both call sites rewired. One confirmed NIT (is_real=true conf 90,
  mutation-verified): `test_resync_excl` asserted the `blockSignals` True/False are PRESENT but not that `setChecked`
  runs BETWEEN them — a reorder (setChecked before the block) would pass, yet that ordering is the load-bearing
  invariant (block BEFORE setChecked so the resync can't re-fire `_on_excl_vis`). **FIXED** (test-only, source
  byte-identical → golden unchanged): now asserts the full interleaved `ns._chk_excl.mock_calls == [blockSignals(True),
  setChecked(False), blockSignals(False)]`; mutation-proved (reordering setChecked before the block now reddens). New
  lesson variant: `assert_has_calls` on ONE child mock pins its order but not the interleaving with SIBLING calls —
  use the PARENT mock's `mock_calls` for cross-method ordering. Suite 946 (1 test hardened); golden 31
  (byte-identity). Synthesis in `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.125: `_click_exclude` (exclude the cell at a BF click) → method + 2 tests.** The exclude
  click-mode dispatcher handler. Ignores double-clicks; a single click maps to view coords and calls
  `_toggle_cell_exclusion(x, y)` (excluding a cell drops its Raman from ALL analysis via the ingest choke-point →
  data-integrity). All-rewrites (`plot`→`self._plot` already an attr), 0 promotions. `[body-identity PROVED]`; 1
  by-value call site rewired (the `.register("exclude", …)` dispatcher entry). 2 tests (single-click → toggle at
  (x, y); double-click ignored), 2 mutations proved (invert the double guard → both tests redden; swap x/y in the
  toggle → single-click test reddens). open() 1,768→1,762 (−6); subscripts flat. Suite 944→946; golden 31.

- 2026-07-11 — **B2.124: `_resync_excl` (sync the excluded-cells checkbox to display state) → method + 1 test.** A
  layer-display resyncer (registered by-value in `_ld_resyncers`): sets `_chk_excl` to match
  `_state[…]["excluded_cells"]["visible"]`, with `blockSignals(True/False)` around the `setChecked` so the resync
  doesn't re-fire `_on_excl_vis`. NEW promotion `_chk_excl`→`self._chk_excl` (created @7544, used by setup + this
  handler → kept the local), rewrite `_state`→`self._state`. `[body-identity PROVED]`; 1 by-value call site rewired
  (`_ld_resyncers.append`). 1 test (setChecked matches the state flag; blockSignals True→False around it), 2
  mutations proved (invert the `bool(...)` value → setChecked assert reddens; drop `blockSignals(True)` →
  block-order assert reddens). open() 1,772→1,768 (−4); subscripts flat. Suite 943→944; golden 31.

- 2026-07-11 — **DUAL REVIEW of the B2.122–B2.123 batch (`165b8b1..HEAD`, review workflow) — CLEAN, no fixes.** Both
  personas confirmed. B2.123 installs EXACTLY `landmarks.default_corner_landmarks()` (verified in landmarks.py:55-58:
  placeholder-only coords, a fresh list each call, no aliasing/fabrication); `active_landmark` cleared (no stale
  index); arms corner 0 only with a BF; the injected `import landmarks as _lmk` resolves to the same cached module.
  Data-scientist noted the destructive-reset (discards prior corners) is BY-DESIGN + identical to the original — not
  a regression. B2.122 is highlight-only (`_select_band` sets a display selection, touches no export/cells/exclusion/
  acquisition); the row-vs-index distinction is pinned by distinct test values. `self._band_list` assigned before
  the connect; both call sites rewired; all 4 tests redden on the stated mutations. Docs-only. Synthesis in
  `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.123: `_quick_add_corners` (replace landmarks with the default corner set) → method + 2 tests.**
  The "quick add corners" convenience: replaces `_state["landmarks"]` with `landmarks.default_corner_landmarks()`,
  clears the active landmark, refreshes the table/overlay/fit, and (if a BF is loaded) arms the first corner. Rewrite
  `_state`→`self._state` + an injected in-method `import landmarks as _lmk` (module alias, not a promotion). 0
  promotions. `[body-identity PROVED]`; 1 call site rewired (`_btn_quick_corners.clicked.connect`). Landmark-adjacent
  but byte-identical (calls the same `default_corner_landmarks()`, no fabricated coords) → 2 tests (replaces with
  the real module defaults + clears active + refreshes + arms corner 0 with BF; no-arm without BF), 2 mutations
  proved (don't clear `active_landmark` → reddens; invert the BF-arm guard → both tests redden). open() 1,779→1,772
  (−7); subscripts flat. Suite 941→943; golden 31.

- 2026-07-11 — **B2.122: `_on_band_row_clicked` (highlight the band for the clicked list row) → method + 2 tests.**
  Clicking a band-list row HIGHLIGHTS that band via `_select_band(bands[row].index)` (export is a separate button);
  no band plan → no-op. All-rewrites (`_state`→`self._state`, `band_list`→`self._band_list` already an attr), 0
  promotions. `[body-identity PROVED]`; 1 call site rewired (`band_list.itemClicked.connect`). 2 tests (row→band.index
  mapping; no-band-plan no-op), 2 mutations proved (drop `.index` → highlights test reddens; remove the None-guard
  early return → no-op test reddens). open() 1,787→1,779 (−8); subscripts flat. Suite 939→941; golden 31.

- 2026-07-11 — **DUAL REVIEW of the B2.119–B2.121 batch (`ca2ac20..HEAD`, review workflow) — CORRECTNESS CLEAN; 2
  confirmed NITs FIXED.** Both personas confirmed all 3: the B2.119 dead-import removal is SAFE (whole-file grep —
  `_QTW`/`_QHV`/`_QAIV` live only inside `_acq_make_table`, `_QTWI` only inside `_acq_cell`, each with its own
  imports → no open()-scope NameError); B2.120's placeholder is empty (no fabricated coords) and arms the new index
  (click path correct end-to-end); B2.121 writes ONLY the display-visibility flag — `_apply_layer_display` never
  touches `c["excluded"]`, so visibility ≠ membership (toggling can't change which cells reach the point
  list/analysis). Also noted `self._state` is assigned once (@5994) and never reassigned → closure-vs-method has
  zero behavioral effect. TWO confirmed test-coverage NITs (same family as before): `test_acq_make_table` didn't
  pin the read-only/no-selection config (the table's stated purpose; conf 85), and `test_on_excl_vis` used a real
  bool so the `bool(on)` coercion was untested. **Both FIXED** (test-only, source byte-identical → golden unchanged):
  the acq test now asserts `editTriggers()==NoEditTriggers` + `selectionMode()==NoSelection`; the excl test now
  also passes `1` and asserts `is True`. Both mutation-proved (NoEditTriggers→AllEditTriggers reddens; drop `bool()`
  reddens). Suite 939 (2 tests hardened); golden 31 (byte-identity). Synthesis in `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.121: `_on_excl_vis` (toggle the excluded-cells overlay visibility) → method + 1 test.**
  Display-only: flips `_state["layer_display"]["excluded_cells"]["visible"]` and re-applies the layer display (the
  purple manual-excluded fill is always built; only its visibility toggles — no coverage rebuild). Only `_state`
  rewrite, 0 promotions. `[body-identity PROVED]`; 1 call site rewired (`_chk_excl.toggled.connect`). 1 test (flag
  + re-apply), 2 mutations proved (invert `bool(on)` → visible assert reddens; drop `_apply_layer_display` → apply
  assert reddens). open() 1,792→1,787 (−5); subscripts flat. Suite 938→939; golden 31.

- 2026-07-11 — **B2.120: `_add_landmark` (append a new empty registration landmark) → method + 1 test.** Appends an
  empty placeholder landmark (`{"label": "P{n+1}", "pixel": None, "stage": None, "z": None}`) to
  `_state["landmarks"]`, rebuilds the landmark table, and arms the new landmark (index len−1) for the next click.
  Only `_state`→`self._state`, 0 promotions. `[body-identity PROVED]`; 1 call site rewired (`_btn_add_lm.clicked.connect`).
  Landmarks feed the image↔stage affine registration, but this adds only an empty placeholder (filled later by
  clicking) so no science computed → 1 test pinning the placeholder shape + P{n+1} label + the armed index; 2
  mutations proved (label `P{n}` instead of `P{n+1}` → reddens; arm `len` instead of `len−1` → reddens). open()
  1,799→1,792 (−7); subscripts flat. Suite 937→938; golden 31.

- 2026-07-11 — **B2.119: `_acq_make_table` (build a compact read-only results table) → method + 1 test; + dead-import
  cleanup.** A pure Qt table factory (doesn't use `self`): builds a `QTableWidget` with one column per header, 0
  rows, read-only + no-selection. Captured 4 Qt aliases (`Qt`/`_QAIV`/`_QHV`/`_QTW`) → injected as 4 in-method
  imports (NOT promotions — they're Qt import aliases, not widgets/state). `[body-identity PROVED]`; 2 call sites
  rewired. **ALSO removed the now-dead open()-level multi-import** (`QTableWidget as _QTW, QTableWidgetItem as
  _QTWI, QHeaderView as _QHV, QAbstractItemView as _QAIV`) — all 4 aliases are now used only inside converted
  methods that carry their own imports (`_QTWI` was orphaned by B2.86 `_acq_cell`; the other 3 by this increment);
  dangling-globals guard + "no open()-level refs" confirm it's safe. 1 test (real widget via `_app`: columns=N,
  header labels, 0 rows), 2 mutations proved (drop `setHorizontalHeaderLabels` → header assert reddens; hardcode 0
  columns → column-count assert reddens). open() 1,818→1,799 (−19: 15-line closure + 3-line dead import); subscripts
  flat. Suite 936→937; golden 31.

- 2026-07-11 — **DUAL REVIEW of the B2.116–B2.118 loader batch (`5180811..HEAD`, review workflow) — CORRECTNESS
  CLEAN; 1 confirmed cosmetic NIT FIXED.** Both personas confirmed all 3 trivial loader delegators byte-identical:
  in-body QFileDialog imports preserved, the `"[bands] "` prefix preserved, `_load_session_path`'s read→apply→return
  order preserved and the `gui_capture.py:1103 load_path(session_path)` consumer satisfied by the bound method; the
  by-value `_targeting_session_ops["load_path"]` registration + both `clicked.connect` sites rewired; exact
  paths/bundle passed untouched, cancel guards intact. One confirmed NIT (is_real=true, conf 80, mutation-verified
  by the reviewer): `test_on_load_band_result_loads_the_chosen_file` pinned only the delegation arg, never the
  `"[bands] "` log prefix, so a dropped prefix would pass silently (MagicMock swallows `_log`). **FIXED** (test-only,
  source byte-identical → golden unchanged): the test now `assert_called_once_with("[bands] loaded 1 band")`;
  mutation-proved (dropping the prefix now reddens). Suite 936; golden 31 (byte-identity). Synthesis in
  `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.118: `_load_session_path` (non-interactive synchronous session load) → method + 1 test.** Reads
  a session bundle (`_read_session`) and applies it (`_apply_session`) on the calling thread, then returns the
  bundle — for scripting + the headless GUI-capture harness (registered by-value in
  `_targeting_session_ops["load_path"]`, which the golden capture scenarios USE, so the golden directly exercises
  it). Trivial delegator, 0 rewrites, 0 promotions. `[body-identity PROVED]`; 1 by-value call site rewired (the
  ops-dict registration). 1 test pinning read→apply→return; mutation-proved (apply `None` instead of the read
  bundle → the apply assert reddens). open() 1,826→1,818 (−8); subscripts flat. Suite 935→936; golden 31 (and the
  golden's `load_path` scenarios re-exercise the real read+apply).

- 2026-07-11 — **B2.117: `_on_load_band_result` (single-file "Load a band result" dialog handler) → method + 2
  tests.** Singular twin of B2.116: loads ONE WITec band-result file via `_load_band_result` (its returned status
  string logged with a "[bands] " prefix). Trivial delegator, 0 rewrites, 0 promotions. `[body-identity PROVED]`;
  1 call site rewired (`btn_load_band_result.clicked.connect`). Acquisition-relevant → 2 tests (delegates the exact
  path; cancel → no-op), 2 mutations proved (invert `if _f` → cancel reddens; wrong arg → delegation test reddens).
  open() 1,833→1,826 (−7); subscripts flat. Suite 933→935; golden 31.

- 2026-07-11 — **B2.116: `_on_load_bands` (the "Load band result files" dialog handler) → method + 2 tests.** Opens
  a multi-select file dialog for WITec band-result CSVs (in-body `QFileDialog` import) and hands the chosen paths
  to `_load_band_results` (which ingests them into the analysis). Trivial delegator, 0 rewrites (no `_state`), 0
  promotions. `[body-identity PROVED]`; 1 call site rewired (`btn_load_bands.clicked.connect`). Acquisition-relevant
  → 2 tests (delegates the chosen paths; cancel/no-files → no-op), 2 mutations proved (invert `if files` → cancel
  test reddens; pass `[]` instead of `files` → the delegation-arg test reddens). open() 1,840→1,833 (−7); subscripts
  flat. Suite 931→933; golden 31.

- 2026-07-11 — **DUAL REVIEW of the B2.112–B2.115 mode-toggle batch (`d3475a2..HEAD`, review workflow) —
  CORRECTNESS CLEAN; 1 confirmed NIT FIXED.** Both personas confirmed all 4 conversions: rewrites resolve, `_logger`
  is a module global (@36), the mutual-exclusion sets + OFF teardowns are byte-preserved, mode flags aren't swapped
  (match the click-router keys), and B2.115's OFF clears `cell_edit_selected` so `_on_delete_cell` can't act on a
  stale selection (verified `int(None)` path is safe). The senior-dev found a REAL test-coverage NIT (adversarially
  UPHELD, conf 95): the two EDIT-mode ON tests asserted only a SUBSET (exclude + the edit sibling) of the 5
  siblings the loop unchecks, so a mutation dropping region/include/blank from the loop tuple would survive
  (MagicMock auto-creates the unasserted attrs). **FIXED** (test-only, source byte-identical → golden unchanged):
  both edit-mode ON tests now `assert_called_once_with(False)` on ALL 5 siblings; mutation-proved (dropping
  `chk_region_mode` from the loop now reddens). The 2nd NIT (seg→edit asymmetric mutual exclusion) is the SAME
  pre-existing quirk noted before — harmless via dispatcher priority, out of scope. Suite 931 (2 tests hardened);
  golden 31 (byte-identity). Synthesis in `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.115: `_toggle_cell_edit` (enter/leave cell-edit mode) → method + 2 tests. COMPLETES the
  mode-toggle cluster.** Twin of `_toggle_nuc_edit` for cells (the last mode toggle). ON sets
  `_state["cell_edit_mode"]` + unchecks the 4 seg-modes + `chk_nuc_edit`; OFF tears down (`cell_draw_active=False`,
  `cell_edit_selected=None` — the id `_on_delete_cell` reads → data-integrity, buffer reset, redraws). Pure rewrite
  (all 6 depgraph "promotions" already attrs, incl. `chk_nuc_edit` from B2.99), 0 promotions; `_logger` module
  global not rewritten. `[body-identity PROVED]`; 1 call site rewired (`chk_cell_edit.toggled.connect`). 2 tests, 2
  mutations proved (invert `if on` → OFF test reddens; drop `cell_edit_selected=None` → OFF selection-clear assert
  reddens). open() 1,855→1,840 (−15); subscripts flat. Suite 929→931; golden 31. All 6 mode toggles now converted.

- 2026-07-11 — **B2.114: `_toggle_nuc_edit` (enter/leave nucleus-edit mode) → method + 2 tests.** A wider-family EDIT
  mode: ON sets `_state["nucleus_edit_mode"]` and unchecks ALL 5 conflicting modes (the 4 seg-modes + `chk_cell_edit`)
  via a `for` loop with a try/except that logs via the `_logger` module global; OFF tears down the edit state
  (`nuc_draw_active=False`, `nucleus_sel_mask=None`, resets the polygon buffer, redraws region + nucleus-selection).
  Pure rewrite — all 6 depgraph "promotions" (`_region_inprog` + 5 checkboxes incl. `chk_cell_edit` from B2.100)
  are already attrs, 0 promotions; `_logger` (module global) correctly NOT rewritten. `[body-identity PROVED]`; 1
  call site rewired (`chk_nuc_edit.toggled.connect`). 2 tests (ON clears all edit siblings incl. cell_edit; OFF
  teardown), 2 mutations proved (invert `if on` → OFF test reddens; drop `nucleus_sel_mask=None` → OFF sel-mask
  assert reddens). open() 1,870→1,855 (−15); subscripts flat. Suite 927→929; golden 31.

- 2026-07-11 — **B2.113: `_toggle_blank_mode` (enter/leave place-blank click-mode) → method + 2 tests.** Twin of
  `_toggle_exclude_mode` (no polygon → no OFF buffer reset). ON sets `_state["blank_pick_mode"]` + unchecks the
  exclude/region/include siblings; OFF just clears the flag. Pure rewrite (all 3 sibling checkboxes already attrs),
  0 promotions. `[body-identity PROVED]`; 1 call site rewired (`chk_blank_mode.toggled.connect`). 2 tests, 2
  mutations proved (invert `if on` → OFF test reddens; drop one sibling's `setChecked(False)` → ON test reddens).
  open() 1,878→1,870 (−8); subscripts flat. Suite 925→927; golden 31.

- 2026-07-11 — **B2.112: `_toggle_include_mode` (enter/leave include-region draw-mode) → method + 2 tests.** Twin of
  `_toggle_region_mode` for the INCLUDE gates. ON sets `_state["include_poly_mode"]` + unchecks exclude/region/blank
  siblings; OFF clears the flag + resets the half-drawn polygon + redraws. PURE REWRITE now (all 4 depgraph
  "promotions" — `_region_inprog`/`chk_blank_mode`/`chk_exclude_mode`/`chk_region_mode` — are already attrs), 0 new
  promotions. `[body-identity PROVED]`; 1 call site rewired (`chk_include_mode.toggled.connect`). 2 tests, 2
  mutations proved (invert `if on` → OFF test reddens; drop the else's `_region_inprog["verts"]=[]` → OFF
  buffer-reset assert reddens). open() 1,890→1,878 (−12); subscripts flat. Suite 923→925; golden 31.

- 2026-07-11 — **DUAL REVIEW of the B2.109–B2.111 batch (`834d932..HEAD`, review workflow) — CORRECTNESS CLEAN.**
  Both personas confirmed all three conversions: the 4 `self._chk_*_mode` promotions are assigned once at their
  creation sites and are the same objects the siblings reference; the create-before-fire order is safe (boxes start
  unchecked → the in-handler `setChecked(False)` emits no `toggled` signal during construction, so no cascade fires
  before every promotion lands); `_state`/`_region_inprog` are the same aliased dicts; the mode flags are NOT
  swapped (`exclude_mode`/`region_poly_mode` match the click-router keys @7386-7389, so no click mis-routing) and
  each ON unchecks exactly the other 3 seg-mode siblings; B2.109's band-recompute delegation is intact. One NIT
  (asymmetric mutual exclusion between the seg-modes and the wider click-mode family — band_click/cell_edit can be
  checked alongside a seg-mode) was verifier-REJECTED (is_real=false, conf 90): it is byte-identical to the original
  closures (PRE-EXISTING, not introduced by this diff) and the CanvasClickDispatcher routes by deterministic
  priority so it is a cosmetic checkbox-state quirk, not a data-integrity/routing bug. No fix (out of scope); noted
  for awareness. Docs-only. Synthesis in `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.111: `_toggle_region_mode` (enter/leave exclude-region draw-mode) → method + 2 tests.** ON sets
  `_state["region_poly_mode"]` + unchecks the exclude/blank/include siblings; OFF clears the flag AND resets the
  half-drawn polygon buffer (+ redraw). ONE new promotion `chk_exclude_mode`→`self._chk_exclude_mode` (@7011); the
  other siblings (`chk_blank_mode`/`chk_include_mode`) and `_region_inprog` are now attrs from B2.110 → rewrites.
  Rewrite `_state`→`self._state`. `[body-identity PROVED]`; 1 call site rewired (`chk_region_mode.toggled.connect`).
  2 tests (ON mutual-exclusion; OFF buffer reset), 2 mutations proved (invert `if on` → OFF test reddens; drop the
  else's `_region_inprog["verts"]=[]` → OFF buffer-reset assert reddens). open() 1,900→1,890 (−10); subscripts flat.
  Suite 921→923; golden 31.

- 2026-07-11 — **B2.110: `_toggle_exclude_mode` (enter/leave exclude click-mode) → method + 2 tests. Starts the
  mode-toggle cluster.** The click modes are mutually exclusive: ON sets `_state["exclude_mode"]` and unchecks the
  region/blank/include mode checkboxes; OFF just clears the flag. THREE NEW promotions —
  `chk_region_mode`/`chk_blank_mode`/`chk_include_mode`→`self._chk_*_mode` (the shared mutual-exclusion set, none
  previously an attr; created @7018/7043/7071 which is AFTER the handler def, i.e. captured as late-binding closure
  vars — the promotions run during open() before any toggle can fire). Rewrite `_state`→`self._state`;
  `chk_exclude_mode` (the connected checkbox) isn't referenced in the body. `[body-identity PROVED]`; 1 call site
  rewired (`chk_exclude_mode.toggled.connect`). 2 tests, 2 mutations proved (invert `if on` → the OFF test's
  don't-touch-siblings assert reddens; drop one sibling's `setChecked(False)` → the ON test reddens). open()
  1,906→1,900 (−6, closure −9 + 3 promotions); subscripts flat. Suite 919→921; golden 31.

- 2026-07-11 — **B2.109: `_on_tol_changed` (band-tolerance spin handler) → method + 1 test.** A change to the band
  tolerance always changes the band layout, so it delegates to `self._on_compute_bands()` (which recomputes the
  band plan + drops the per-band lifecycle state). Trivial 1-call delegator, 0 rewrites, 0 promotions.
  `[body-identity PROVED]`; 1 call site rewired (`band_tol_spin.valueChanged.connect`). Acquisition-relevant → 1
  test pinning the recompute, mutation-proved (drop the `_on_compute_bands()` call → reddens). open() 1,910→1,906
  (−4); subscripts flat. Suite 918→919; golden 31.

- 2026-07-11 — **DUAL REVIEW of the B2.107–B2.108 batch (`600a9b6..HEAD`, review workflow) — CORRECTNESS CLEAN;
  1 optional NIT applied.** Both personas confirmed correctness: attrs assigned before their connects and never
  reassigned; `_state` is the same dict the callable is registered into; the `"_update_acq_estimate"` string literal
  is byte-identical at read (5775) and write (6993/6995) sites; and — the data-sensitive check — B2.108's
  acquisition-time estimate recomputes on EVERY points/cell change (outside the preview-checkbox guard, matching the
  original), with the `if _acb:` guard preserving the safe pre-registration no-op. Senior-dev raised a
  test-completeness NIT (the checked-path test asserts `_hide_loading.called` but doesn't exercise the finally's
  EXCEPTION path); the adversarial verifier REJECTED it as not-a-defect for this body-identical diff (conf 73). The
  observation is factually true, so I applied the cheap hardening anyway (test-only, source byte-identical → golden
  unchanged): a new `test_on_show_bands_toggled_hides_the_spinner_even_if_render_raises` sets
  `_refresh_band_overlay.side_effect = RuntimeError` and asserts `_hide_loading` still runs — mutation-proved that
  the happy-path test SURVIVES moving `_hide_loading` out of the finally while the new test REDDENS, closing the
  gap. Suite 917→918; golden 31 (byte-identity). Synthesis in `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.108: `_on_ppc_changed` (points-per-cell spin handler) → method + 2 tests.** Points/cell drives
  the sample-point preview (only when the preview checkbox is on) and ALWAYS the acquisition-time estimate
  (re-fetched from `_state["_update_acq_estimate"]` as a by-value callable). All-rewrites (`_state`→`self._state`,
  `chk_preview_pts`→`self._chk_preview_pts` — already an attr @6864), 0 promotions; the `"_update_acq_estimate"`
  STRING literal was correctly NOT rewritten (only the `_state` name). `[body-identity PROVED]`; 1 call site rewired
  (`pts_per_cell_spin.valueChanged.connect`). 2 tests, 2 mutations proved (invert the `isChecked` guard →
  skips-preview test reddens; drop `_acb()` → the always-estimate assert reddens). open() 1,918→1,910 (−8);
  subscripts flat. Suite 915→917; golden 31.

- 2026-07-11 — **B2.107: `_on_show_bands_toggled` (show/hide the focal-band overlay) → method + 2 tests.** The "Show
  bands on image" checkbox handler. Unchecked → refresh the overlay (cheap hide), no spinner; checked → show a
  loading spinner, rebuild+refresh, hide the spinner in a `finally`. All-rewrites (`chk_show_bands`→
  `self._chk_show_bands` — already an attr @6331, so a rewrite not a promotion; no `_state`), 0 promotions.
  `[body-identity PROVED]`; 1 call site rewired (`chk_show_bands.toggled.connect`). Display-only → 2 tests, 2
  mutations proved (invert the `isChecked` guard → the unchecked/no-spinner test reddens; drop the finally's
  `_hide_loading()` → the checked test reddens). open() 1,927→1,918 (−9); subscripts flat. Suite 913→915; golden 31.

- 2026-07-11 — **DUAL REVIEW of the B2.104–B2.105 batch (`3722e62..HEAD`, review workflow) — 1 REAL NIT FOUND +
  FIXED.** Both personas confirmed correctness (senior-dev independently re-verified `_load_bf` deadness by
  whole-repo grep + validated the 3 reworded comments; both confirmed B2.105's seams/wiring/twin-correctness). The
  DATA-SCIENTIST lens caught a genuine data-integrity test gap (adversarially UPHELD, confidence 80): the
  gate-clear tests advertised "keeping the other gates" but never PINNED it — a regression that ALSO cleared the
  sibling gate (`include_polys`/`region_polys`) would pass, because the mocked `_recompute_spatial_gates` doesn't
  touch `_state`. Domain impact is real: `_recompute_spatial_gates` reads `include_polys` and excludes cells
  "outside all" of them, so silently clearing them pulls out-of-include cells back into acquisition scope / the
  WITec point list. The gap existed in BOTH twins (B2.98's include test AND B2.105's region test). **FIXED here**
  (test-only, `src/raman/targeting/targeting_window.py` byte-identical → golden unchanged): each test now seeds the OTHER gate as a
  sentinel and asserts it survives the clear; both cross-gate guards mutation-proved (injecting a cross-clear
  reddens the sentinel assert). This is the "data-scientist lens checks the domain invariant, dev lens checks the
  diff" pattern paying off. Suite 913 (2 tests hardened, none added); golden 31 (byte-identity). Synthesis in
  `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.105: `_clear_region_polys` (reset the exclude-region spatial gates) → method + 1 test.** The
  exclude-gate twin of B2.98's `_clear_include_polys`. Empties `_state["region_polys"]` (keeping the include gates)
  and the in-progress buffer, recomputes the spatial gates, redraws, writes an `exclude_region_cleared` audit row.
  All-rewrites (`_state`→`self._state`, `_region_inprog`→`self._region_inprog` already attr), 0 promotions.
  `[body-identity PROVED]`; 1 call site rewired (`btn_clear_regions.clicked.connect`). Data-integrity relevant
  (changes acquisition scope) → 1 test, 2 mutations proved (neutralize the `region_polys` clear → reddens; drop
  `_recompute_spatial_gates()` → reddens); the clear line has a twin @5298 so the mutation was line-targeted (5750).
  open() 1,937→1,927 (−10); subscripts flat. Suite 912→913; golden 31.

- 2026-07-11 — **B2.104: DELETE the dead synchronous `_load_bf` closure.** depgraph top (yield/cost 9.0), but a
  dead-code check found it UNREFERENCED: the E9 migration moved BF loading to `_load_bf_async` via
  `qt_worker.run_in_thread`, orphaning this synchronous version. Exhaustive verification — no call site, no
  by-value pass, no string/getattr reference, no cross-module use anywhere in src (only 3 stale comments + the
  def; the drop handler is patched to `self._load_bf_async` @7313). Deleted the 9-line def and fixed the 3
  dangling comment references (→ `_load_bf_async` for the drop handler, `_read_bf_arrays` for the overview, and a
  generic "the BF load" for the stitch-order note). No behavior change (unreachable code); the full suite + golden
  are the PROOF of deadness (they stay green → nothing used it). Dangling-globals guard clean. open() 1,946→1,937
  (−9); subscripts flat. Suite 912 (unchanged — deletion, no new tests); golden 31.

- 2026-07-11 — **DUAL REVIEW of B2.103 (`8983e9d..HEAD`, review workflow) — CLEAN, no fixes.** Solo review because
  it touches the stage-registration path. Two personas + adversarial-verify; both ZERO findings. Senior-dev:
  `_STAGE_TEST_DEFAULTS` defined exactly once at module scope @59 with byte-identical values, open()-local fully
  removed, no other referencer, no silent rebind; `self._chk_test_defaults` assigned before `toggled.connect` and
  never reassigned; `self._state = _state` (@5823) aliases the same AppState. Data-scientist: the FILL is
  byte-for-byte (`[float(xd), float(yd)]`, x-then-y, guarded `i < len(lms)`) so no transpose/round/reorder can
  reach a WITec target; CLEAR sets the same indices; the 4 constant tuples are byte-identical to the removed
  block; and — since NO `setChecked` on this checkbox exists anywhere — it cannot auto-fire on a normal load and
  clobber real stage coords. Both mutations (isChecked invert, coord swap) redden. Docs-only. Synthesis in
  `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.103: `_on_toggle_test_defaults` (fill/clear landmark stage coords from a dev fixture) → method
  + 2 tests. First CONSTANT LIFT in a while.** The "Fill test defaults (temp)" checkbox handler: reads the checkbox
  state and either fills each landmark's `["stage"]` from `_STAGE_TEST_DEFAULTS` or clears them, then rebuilds the
  landmark table + refreshes fit accuracy. Lifted the pure constant `_STAGE_TEST_DEFAULTS` (4 hardcoded BL/TL/TR/BR
  stage-coord tuples, used ONLY by this closure) to module scope @59 and removed the open()-local def; the method's
  reference is AST-unchanged (resolves to the module global). NEW promotion `chk_test_defaults`→
  `self._chk_test_defaults` (widget used by toggle/layout → kept the local); rewrite `_state`→`self._state`.
  `[body-identity PROVED]`; 1 call site rewired (`chk_test_defaults.toggled.connect`). Touches landmark stage data
  (test values only) → 2 tests pinning the fill (positionally, against the real module constant) + the clear; 2
  mutations proved (invert `isChecked` → fill test reddens; swap `[float(xd),float(yd)]` coord order → fill test
  reddens). open() 1,964→1,946 (−18: closure + constant def both left open()); subscripts flat. Suite 910→912;
  golden 31. (Unreviewed → include in the next batch review, since it touches the stage-registration path.)

- 2026-07-11 — **DUAL REVIEW of the B2.101–B2.102 batch (`5c74e54..HEAD`, review workflow) — CLEAN, no fixes.** Two
  personas + adversarial-verify; both returned ZERO findings. The senior-dev VALIDATED the B2.101 `Qt`-import
  calibration: open() runs `from qtpy.QtCore import Qt` @5744, and the handler only fires via
  `sigMouseClicked.connect` @7378 AFTER open() returns to the event loop, so qtpy.QtCore is always in `sys.modules`
  by click-time → the in-method import is a cached lookup+getattr that cannot realistically raise; the theoretical
  "ImportError escapes the try" path is UNREACHABLE, behaviorally identical to the original captured free var. Also
  confirmed: `self._click_dispatcher` (@7376) is assigned before the connect and before any click-driven read
  (@5709), never reassigned; B2.102's `self._region_inprog` shares the same dict the sibling closures read (verts
  reset via `["verts"]=[]`, never rebound) so no half-drawn mask can be committed / wrong component selected;
  neither handler touches point list / FL / gates / band plan; all 6 tests mutation-proven RED. Docs-only.
  Synthesis in `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.102: `_click_nucleus_edit` (route a BF click in nucleus-edit mode) → method + 3 tests.** The
  exact twin of `_click_cell_edit` (B2.97) for nuclei. Maps the scene click to view coords via `self._plot`, then
  routes — drawing + double-click → `_commit_nuc_draw`; drawing + single → append a vertex to `self._region_inprog`
  + redraw; not drawing → `_select_nucleus_at`. All-rewrites (`plot`→`self._plot`, `_state`→`self._state`,
  `_region_inprog`→`self._region_inprog` — all already attrs), 0 promotions. `[body-identity PROVED]`; 1 by-value
  call site rewired (the `.register("nucleus_edit", …)` dispatcher entry). 3 branch tests, both branch conditions
  mutation-proved (invert draw-active → select-test reddens; invert double → commit-test reddens; the `if
  event.double()` twin was line-targeted @5717). open() 1,976→1,964 (−12); subscripts flat. Suite 907→910; golden 31.

- 2026-07-11 — **B2.101: `_on_plot_mouse_clicked` (route a BF canvas click to the dispatcher) → method + 3 tests.**
  The single `sigMouseClicked` handler on the BF plot. Ignores non-left clicks, requires a BF image, then hands the
  event to the `CanvasClickDispatcher`. NEW promotion `_click_dispatcher`→`self._click_dispatcher` (object created
  by an 8-line chained builder @7352, promoted after the full statement), rewrite `_state`→`self._state`, plus an
  INJECTED in-method `from qtpy.QtCore import Qt` (there is no module-level `Qt`; it was an open()-local free var).
  The import lands after the docstring, just OUTSIDE the best-effort `try` — immaterial because `from qtpy.QtCore
  import Qt` only rebinds an already-loaded name (qtpy is a hard dep imported at module load) so it cannot fail.
  `[body-identity PROVED]`; 1 call site rewired (`plot.scene().sigMouseClicked.connect`). 3 tests, 2 mutations
  proved (invert the `!= Qt.LeftButton` guard → dispatch test reddens; invert the `bf_img is None` guard →
  require-BF test reddens). open() 1,987→1,976 (−11); subscripts flat. Suite 904→907; golden 31.

- 2026-07-11 — **DUAL REVIEW of the B2.98–B2.100 batch (`f64cd76..HEAD`, review workflow) — CLEAN, no fixes.** Two
  personas (senior-dev + data-scientist) in parallel with an adversarial-verify stage; both returned ZERO findings.
  Confirmed: the two NEW widget promotions (`self._chk_cell_edit` @7514, `self._chk_nuc_edit` @7635) are each
  assigned once at the QCheckBox creation site inside open() BEFORE the toggle/layout wiring and the button-connect
  lambdas, never reassigned, so the promoted attr is the identical widget the sibling handlers use (setChecked
  fires the real widget). B2.98 empties ONLY `include_polys` (not `region_polys` → exclusion gates preserved),
  recompute reads both poly sets so cells correctly return to scope, audit row written; the include-clear TWIN at
  5289 is the distinct `_apply_bf_loaded` new-BF invalidation path — correctly untouched, not confused. B2.99/B2.100
  perturb no acquisition/science data. Both flagged a theoretical unpinned clear-before-recompute ORDERING gap but
  agreed it can't manifest given machine-proved body-identity → below the confidence bar. Docs-only. Synthesis in
  `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.100: `_start_cell_draw` (enter cell-drawing mode) → method + 2 tests.** Twin of B2.99 for cells
  (one guard: redraw needs a selected cell). Flips `cell_edit_mode`/`cell_draw_active`/`cell_draw_purpose`, checks
  the edit checkbox, resets the in-progress polygon buffer. NEW promotion `chk_cell_edit`→`self._chk_cell_edit`
  (widget @7512, used by 5 other sites → kept the local), plus rewrites `_state`→`self._state`, `_region_inprog`→
  `self._region_inprog`. `[body-identity PROVED]`; 2 call sites rewired (the `_btn_draw_cell`/`_btn_redraw_cell`
  lambdas). 2 tests, 2 mutations proved (invert the redraw guard → reddens; drop the promoted
  `self._chk_cell_edit.setChecked(True)` → reddens). open() 1,997→1,987 (−10); subscripts flat. Suite 902→904;
  golden 31. (B2.98–B2.100 now accumulated unreviewed → dual review next.)

- 2026-07-11 — **B2.99: `_start_nuc_draw` (enter nucleus-drawing mode) → method + 3 tests. open() < 2,000.** The
  Draw/Redraw-nucleus button handler (depgraph top, 4.0). Guards (redraw needs a selected nucleus; any draw needs a
  BF image), then flips `nucleus_edit_mode`/`nuc_draw_active`/`nuc_draw_purpose`, checks the edit checkbox, and
  resets the in-progress polygon buffer. First conversion in a while that needed a REAL promotion:
  `chk_nuc_edit`→`self._chk_nuc_edit` (widget, added `self._x = x` at the creation site @7633, kept the local —
  4 other refs use it), plus rewrites `_state`→`self._state`, `_region_inprog`→`self._region_inprog`.
  `[body-identity PROVED]`; 2 call sites rewired (the `_btn_draw_nuc`/`_btn_redraw_nuc` lambdas). 3 tests, 2
  mutations proved (invert the redraw guard → redraw-requires-selection test reddens; drop the promoted
  `self._chk_nuc_edit.setChecked(True)` → activation test reddens, proving the promotion is exercised). open()
  2,009→1,997 (−12, now under 2,000 — 72.6% below the 7,279 audit); subscripts flat. Suite 899→902; golden 31.

- 2026-07-11 — **B2.98: `_clear_include_polys` (reset the include-region spatial gates) → method + 1 test.** The
  "Clear include regions" button handler (depgraph top, yield/cost 5.0). Empties `_state["include_polys"]` and the
  in-progress poly buffer, recomputes the spatial gates (all cells back in scope minus exclusions), redraws, and
  writes an `include_region_cleared` audit-log row. Rewrites `_state`→`self._state`, `_region_inprog`→
  `self._region_inprog` (already an attr — rewrite, not a promotion); 0 new promotions. `[body-identity PROVED]`;
  1 by-value call site rewired (`btn_clear_includes.clicked.connect`). Data-integrity relevant (changes acquisition
  scope) → 1 test, 2 mutations proved (neutralize the `include_polys` clear → reddens; drop
  `_recompute_spatial_gates()` → reddens); the clear line has a twin @5289 so the mutation was line-targeted (5662).
  open() 2,020→2,009 (−11); subscripts flat. Suite 898→899; golden 31.

- 2026-07-11 — **DUAL REVIEW of the `_click_cell_edit` cluster (B2.96 + B2.97, `bb0ff56..HEAD`) — CLEAN, no fixes.**
  Ran as a review WORKFLOW: two personas (senior-dev + data-scientist) in parallel, each with an adversarial-verify
  stage gated behind any finding. Both returned ZERO findings, so nothing to refute. Independently confirmed: all
  three seams (`self._state` @5735, `self._plot` @5777, `self._region_inprog` @6011) are assigned exactly once
  inside open() before the dispatcher registers and before any Qt click can fire, and never reassigned — so the
  method's `self._region_inprog["verts"].append(...)` mutates the same shared buffer the sibling polygon handlers
  read; the by-value `.register("cell_edit", …, self._click_cell_edit)` rewire matches the positional
  `handler(event)` dispatch (canvas_click.py:46); the delete-critical write path is preserved (int-coerced id;
  empty click → None, no stale-id leak into `_on_delete_cell`; no WITec/FL/gate/band-plan perturbation); the 5 new
  tests are adequately pinned. Docs-only increment. Synthesis in `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.97: `_click_cell_edit` (route a BF click in cell-edit mode) → method + 3 tests. CLOSES the
  `_click_cell_edit` cluster.** The canvas-dispatcher handler for cell-edit mode: maps the scene click to view
  coords via `self._plot`, then routes — drawing + double-click → `_commit_cell_draw`; drawing + single → append a
  vertex to `self._region_inprog` + redraw; not drawing → `_select_cell_at` (B2.96). Rewrites `plot`→`self._plot`,
  `_state`→`self._state`, `_region_inprog`→`self._region_inprog` (all 3 REWRITES — targets already attrs; `_select_cell_at`
  already `self.`-qualified from B2.96); 0 new promotions. `[body-identity PROVED]`; 1 by-value call site rewired
  (the `.register("cell_edit", …)` dispatcher entry). 3 tests, both branch conditions mutation-proved (invert
  draw-active → select-test reddens; invert double → commit-test reddens). open() 2,032→2,020 (−12); subscripts
  flat. Suite 895→898; golden 31. Cluster complete → DUAL REVIEW next.

- 2026-07-11 — **B2.96: `_select_cell_at` (click-to-select a cell in edit mode) → method + 2 tests.** Leaf of the
  `_click_cell_edit` cluster. Records the picked cell's id (int-coerced) in `_state["cell_edit_selected"]` — which
  `_on_delete_cell` reads — then redraws the selection overlay; no cell → clears the selection. Pure `_state` seam,
  0 promotions (touches neither `plot` nor `_region_inprog`). `[body-identity PROVED]`; 1 call site rewired (inside
  the still-closure `_click_cell_edit`). Data-integrity relevant → 2 mutation-proved tests (records the int-coerced
  id; clears a stale selection on an empty click). open() 2,042→2,032 (−10); subscripts flat. Suite 893→895; golden 31.

- 2026-07-11 — **DUAL REVIEW of the B2.92–B2.95 batch (`2e6f36b..HEAD`, two personas).** Both converge: NO
  correctness defects. Senior-dev: all 4 conversions resolve (`self.`-seam + `central`→`self._central` never
  reassigned), `_on_delete_cell` removes exactly the id-matched cell and mutates the *same* stored list object
  (the `or []` detached case only occurs when `_tgt` is always None → early return, so aliasing is never a
  silent no-op), call sites rewired. Data-scientist: display-only band select/highlight touch no
  `band_plan`/`band_cells`/`bands_exported`; FL/delete data-integrity paths byte-preserved. Three test-hardening
  NITs fixed (test-only, source byte-identical → golden 31 unaffected): (1) pin `_band_index_at_pixel` gets
  `(x, y)` in order (a MagicMock swallowed a positional swap); (2) `_on_load_fl` cancel branch (`("","")` → no
  load); (3) direct `_select_band` body test (int-coercion + both redraws) — all three mutation-proved to redden.
  Suite 891→893 (+2 new tests; the coord-order pin was an added assertion, not a new test); golden 31. Synthesis
  in `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.95: `_on_load_fl` (the "Load FL" dialog handler) → method + 2 tests.** Guards on a
  brightfield, then dialog → `_load_fl_async`. `_state.get` + `central` seams; QFileDialog in-body.
  `[body-identity PROVED]`; 1 call site rewired. 2 mutation-proved tests (no-BF guard; FL-load delegation).
  open() 2,054→2,042 (−12); subscripts 420 (flat). Suite 889→891; golden 31.

- 2026-07-11 — **B2.94: `_handle_band_click` (map a BF click to a band highlight) → method + 2 tests.** Completes
  the `_handle_band_click` cluster. `_band_index_at_pixel` → guard → `_select_band`. `_state.get` seam, 0
  promotions. `[body-identity PROVED]`; 1 call site rewired. 2 mutation-proved tests (highlight + no-band no-op).
  open() 2,066→2,054 (−12); subscripts 420 (flat). Suite 887→889; golden 31.

- 2026-07-11 — **B2.93: `_select_band` (highlight a band without exporting) → method.** Leaf of the
  `_handle_band_click` cluster; sets `selected_band` + calls the converted `_apply_band_row_highlight` +
  `_update_band_sel_edge`. `_state` seam only, 0 promotions. `[body-identity PROVED]`; 2 call sites rewired. No
  dedicated test (trivial delegator). open() 2,075→2,066 (−9); subscripts 420 (flat). Suite 887; golden 31.

- 2026-07-11 — **B2.92: `_on_delete_cell` (delete the edit-selected cell) → method + 2 tests.** Removes the
  selected cell from `mosaic_cells` (drops its Raman from analysis) + resyncs labels. `_state` seam only, 0
  promotions. `[body-identity PROVED]`; 1 call site rewired. Data-integrity relevant → 2 mutation-proved tests
  (removes only the selected cell; no-op without a selection; the `== _sel` mutation line-targeted from ≥3 twin
  sites). open() 2,087→2,075 (−12); subscripts 420 (flat). Suite 885→887; golden 31.

- 2026-07-11 — **DUAL REVIEW of the B2.88–B2.91 batch (`72a6ac5..HEAD`, two personas).** Both converge: NO
  correctness defects (distinct widget pairs, promotions-before-read, dead-`os` genuinely dead, laser physics
  self-consistent — no factor-of-2). One test-hardening NIT fixed (test-only): the `_load_scan_file` guard test
  set both labels+plp None so it under-pinned the OR-guard → added a `labels="L", plp=None` case (mutation-proved:
  dropping `not plp` now reddens). App source byte-identical → golden 31 unaffected. Suite 885. Synthesis in
  `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.91: `_toggle_laser_circle` (show/hide the laser-spot Airy-disk circle) → method + 2 tests.**
  Twin of B2.90; diameter 2·`_laser_spot_radius_px()`, guarded on µm/px scale. No `_state`; `plot`/`_laser_circle`
  rewrites + 1 promotion (`btn_laser_spot`). `[body-identity PROVED]`; 1 call site rewired. 2 mutation-proved
  tests (guard + 2r sizing). open() 2,104→2,087 (−17); subscripts 420 (flat). Suite 883→885; golden 31.

- 2026-07-11 — **B2.90: `_toggle_err_circle` (show/hide the landmark-fit error circle) → method + 2 tests.**
  Toggles a 2·worst_px-diameter circle; guards no-fit. `_state` seam + `plot`/`_err_circle` rewrites + 1
  promotion (`btn_err_circle`). `[body-identity PROVED]`; 1 call site rewired. 2 mutation-proved tests (guard +
  2r sizing; the sizing anchor was indent-disambiguated from a twin site). open() 2,121→2,104 (−17); subscripts
  420 (flat). Suite 881→883; golden 31.

- 2026-07-11 — **B2.89: `_on_scalebar_moved` (scale-bar drag handler) → method + 1 test.** Stores the dragged
  ROI position (× stitch overview_factor) + angle into `state["scale_bar"]`, repositions the label. `_state`
  seam + `_scalebar_roi` rewrite + `_sb` in-method import. `[body-identity PROVED]`; 1 call site rewired. Golden
  never drags the ROI → 1 mutation-proved test pins the overview-factor scaling. open() 2,135→2,121 (−14);
  subscripts 420 (flat). Suite 880→881; golden 31.

- 2026-07-11 — **B2.88: `_load_scan_file` (the "Load Raman scan file" dialog handler) → method + 2 tests.**
  Guards cells+point-list, then dialog → the golden-covered `_apply_scan_from_path`. `central`+`QFileDialog`
  seams; removed the dead `import os as _os`. `[body-identity PROVED]`; 1 call site rewired. 2 mutation-proved
  tests (the guard + the delegation). open() 2,151→2,135 (−16); subscripts 420 (flat). Suite 878→880; golden 31.

- 2026-07-11 — **DUAL REVIEW of the B2.84–B2.87 batch (`002830b..HEAD`, two personas).** Both converge: NO
  correctness defects (all body-identical + correct; the `_load_fl_from_path` deletion + FL paths verified). One
  real test-coverage gap fixed (test-only): `_update_acq_estimate`'s per-band table-fill loop was untested, so
  the `acquisition_time` field→column mapping (n_cells→col2, n_spots→col3) was unguarded → added a
  mutation-proved column-mapping test (swap reddens) + a sensitivity-bold test + pinned the
  `time_per_spot_s`/`sensitivity` arg orders + the `_load_bf_async` worker-fn binding. `targeting_window.py`
  byte-identical to parent → golden unaffected (31). Suite 876→878. Synthesis in `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.87: `_update_acq_estimate` (acquisition-time estimate orchestrator) → method + 3 tests.**
  Reads the acq spinners → the untouched `acquisition_time` arithmetic → fills the per-band/whole-sample/
  sensitivity tables. `_state` seam + 3 spinner rewrites + 5 NEW promotions. `[body-identity PROVED]`; 4 refs
  rewired incl. the by-value `_state["_update_acq_estimate"]=` registration (string-key retrievals untouched). 3
  mutation-proved tests pin the orchestration (integ guard; `total_seconds` arg ORDER; banded→estimate branch).
  open() 2,216→2,151 (−65; 70% below audit); subscripts 420 (flat). Suite 873→876; golden 31. RESEARCH_NOTEBOOK
  entry. Completes the `_update_acq_estimate` cluster.

- 2026-07-11 — **B2.86: `_acq_cell` (acquisition-estimate table-cell factory) → method.** First leaf of the
  `_update_acq_estimate` cluster; a trivial QTableWidgetItem factory. `_QTWI`+`Qt` in-method imports; no `_state`.
  `[body-identity PROVED]`; 7 call sites rewired. No dedicated test (trivial UI factory). open() 2,225→2,216;
  subscripts 420 (flat). Suite 873; golden 31.

- 2026-07-11 — **B2.85: DELETE the dead `_load_fl_from_path` closure.** depgraph listed it as a conversion
  target, but grep found zero call sites (stale "used by session restore" docstring; both live FL paths bypass
  it — interactive → `_load_fl_async`, restore → `_apply_fl_loaded` on the decoded bundle). Deleted per the
  dead-code rule (verified by grep + dangling guard). open() 2,240→2,225 (−15); **subscripts 422→420** (ratcheted
  `MAX_SUBSCRIPTS` down). Suite 873; golden 31 (real `_restore_fl` FL path unchanged). RESEARCH_NOTEBOOK entry.

- 2026-07-11 — **B2.84: `_load_bf_async` (interactive worker-thread BF load) → method + 3 tests.** The twin of
  `_load_session` (concurrency guard → worker read → `_on_done` applies via `_apply_bf_loaded`). 0 promotions;
  `_state` seam only. `[body-identity PROVED]`; 2 call sites rewired (the `central._on_drop` by-value handler +
  a call). Removed the dead `threading` import (post-conversion cleanup). 3 mutation-proved tests (guard,
  kick-off, both `_on_done` branches). open() 2,269→2,240 (−29); subscripts 422 (flat). Suite 870→873; golden 31.

- 2026-07-11 — **DUAL REVIEW of the `_load_session` cluster (B2.75–B2.83, `ddadf66..HEAD`, two personas).**
  Both converge: all 9 conversions body-identical + correct (restore ORDER byte-preserved; data-sci
  mutation-tested the order-pin test). Two real test-COVERAGE gaps FIXED: (1) `_apply_bf_loaded` had NO direct
  test and my "golden fingerprints bf_img+levels" claim was FALSE (no golden value-pins the restored image/
  levels) → added a mock-self test pinning `bf_base_levels`+`setImage(autoLevels=False)`+FOV-invalidations
  (mutation-proved) and corrected the RESEARCH_NOTEBOOK claim; (2) `_load_session`'s nested `_on_done` was
  untested → added a callback test for both branches. Plus: removed 2 dead imports (`_os` in `_apply_session`,
  `threading` in `_load_session`), reworded a stale comment, strengthened the commit test to `assert_called_once`
  + a commit-skipped-on-failure test. Golden unaffected (cleanups + tests). Suite 867→870; golden 31. Full
  synthesis in `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.83: `_load_session` (interactive session-open entry) → method + 3 tests. CLUSTER COMPLETE.**
  File dialog → worker read → main-thread apply. `_state` + `central` seams + `QFileDialog` in-method import.
  `[body-identity PROVED]`; 1 call site rewired (the by-value File-menu registration). Not golden-covered → 3
  mutation-proved tests (concurrency guard, happy path, cancel no-op). open() 2,301→2,269 (−32); subscripts 422
  (flat). Suite 864→867; golden 31. **The `_load_session` cluster (9 closures, B2.75–B2.83) is complete; DUAL
  REVIEW due.** open() is now 2,269 (from 7,279 at audit = 69% cut).

- 2026-07-11 — **B2.82: `_apply_session` (main-thread session-restore ORCHESTRATOR) → method + 2 tests.**
  Surfaces warnings/skipped, calls the 11 `_restore_*` leaves in the documented order, commits the scratch.
  `_sio` in-method import; no `_state`. `[body-identity PROVED]`; 2 call sites rewired. 2 mutation-proved tests
  pin the exact restore ORDER + the commit (a reorder can still land the same golden fingerprint) and the
  warning surfacing. Noted for the cluster review: `import os as _os` is unused dead code (pre-existing). open()
  2,339→2,301 (−38); subscripts 422 (flat). Suite 862→864; golden 31.

- 2026-07-11 — **B2.81: `_restore_bf` (session-restore of the brightfield + orig name) → method + 2 tests.**
  `_load_session` leaf; applies the saved BF via `_apply_bf_loaded` and resolves the display name from the
  manifest (`filename` preferred, `stored_as` fallback). `_state` + `lbl_bf_filename` seams. `[body-identity
  PROVED]`; 1 call site rewired. 2 mutation-proved tests pin the manifest-name resolution. open() 2,348→2,339;
  subscripts 422 (flat). Suite 860→862; golden 31.

- 2026-07-11 — **B2.80: `_apply_bf_loaded` (main-thread half of a BF load) → method.** The largest closure of
  the `_load_session` cluster (80 L): pushes the `_read_bf_arrays` dict into the viewer + resets all
  FOV-dependent state. `_state` seam + 15 already-attr rewrites + 2 NEW promotions (`lbl_bf_filename`,
  `_CORNER_LABELS`). `[body-identity PROVED]`; 3 call sites rewired. Science-adjacent: runs during the
  save_session golden's load (fingerprints bf_img+levels), so body-identity + golden are the proof — no
  dedicated unit test (would duplicate the golden). open() 2,427→2,348 (−79); subscripts 422 (flat). Suite 860;
  golden 31. RESEARCH_NOTEBOOK entry added.

- 2026-07-11 — **B2.79: `_restore_stitch` (session-restore of the stitched montage) → method + 2 tests.**
  `_load_session` leaf; restores `state["stitch"]` + re-enables level-of-detail zoom iff the bundle has a
  montage. `_state` seam only. `[body-identity PROVED]`; 1 call site rewired. Single-tiff migration ⇒ golden
  session has no stitch → 2 mutation-proved tests pin the conditional. open() 2,438→2,427; subscripts 422
  (flat). Suite 858→860; golden 31. **Completes the simple no-dep leaves of the `_load_session` cluster.**

- 2026-07-11 — **B2.78: `_do_reset_corners` (reset to the 4 empty corner landmarks) → method + 1 test.**
  `_load_session` leaf (dep of `_apply_bf_loaded`); resets default corner landmarks + clears the selection +
  refreshes. `_state` seam + `_lmk` in-method import. `[body-identity PROVED]`; 1 call site rewired. On the
  restore path the defaults are overwritten, so the golden doesn't strongly guard it → 1 mutation-proved test
  pins the reset. open() 2,447→2,438; subscripts 422 (flat). Suite 857→858; golden 31.

- 2026-07-11 — **B2.77: `_restore_point_list` (session-restore of the point-list path) → method + 2 tests.**
  `_load_session` leaf; restores `state["point_list_path"]` iff present + clears the stale cell/blank dot
  overlays. `_state` + `_cells_item`/`_blanks_item` seams. `[body-identity PROVED]`; 1 call site rewired. Golden
  session's point_list_path is null → 2 mutation-proved tests pin the path-restore branch (restores exact path +
  clears; skips empty). open() 2,455→2,447; subscripts 422 (flat). Suite 855→857; golden 31.

- 2026-07-11 — **B2.76: `_restore_scan` (session-restore of the Raman scan coverage) → method + 2 tests.**
  `_load_session` leaf; re-applies the coverage overlay via the golden-covered `_apply_scan_from_path` iff the
  bundle has a scan_path, swallowing apply errors. Zero rewrites. `[body-identity PROVED]`; 1 call site rewired.
  The golden session's scan_path is null, so 2 mutation-proved tests pin the conditional (applies exact path;
  skips empty/absent). open() 2,463→2,455; subscripts 422 (flat). Suite 853→855; golden 31.

- 2026-07-11 — **B2.75: `_read_session` (thin session-bundle read delegator) → method.** First leaf of the
  `_load_session` cluster. 5-line delegator to `session_io.read_session`; `_sio` in-method, `_results_embcache_path`
  → self attr, `_exclusions_log_path` left as the module-level global. `[body-identity PROVED]`; 2 call sites
  rewired. No dedicated test — the `save_session` golden's load path exercises the delegation + callable wiring
  end-to-end (wrong callable ⇒ wrong fingerprint). open() 2,468→2,463; subscripts 422 (flat). Suite 853; golden 31.

- 2026-07-11 — **DUAL REVIEW of the B2.71–B2.74 cluster (`a52fcf6..HEAD`, two independent subagent personas).**
  Both converge: NO BLOCKER/MAJOR/MINOR defects — all 4 conversions faithful, call sites (incl. by-value
  hand-offs) resolve, BF numerics byte-preserved, `_compute_band_plan` untouched + genuinely golden-pinned,
  tests sound. One consensus finding FIXED here: deleted the stale `# defined later; resolved at call time`
  comment at `targeting_window.py:5185` (closure-era forward-ref note, now false — the method is defined earlier
  at 1961). NITs dispositioned without churn (float32-accumulator memory property already documented in-code;
  `⚠` display branch unpinned; pre-existing RGBA-alpha averaging). Comment-only edit → golden provably
  unaffected (31-green at parent `49c2f6e`). Full synthesis in `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.74: `_on_compute_bands` (the "Compute bands" click handler) → method + 2 tests.**
  Orchestration only (the science `_compute_band_plan` is untouched and its output is pinned by the
  `band_compute` golden). `_state` seam + 3 already-promoted widget rewrites. `[body-identity PROVED]`; 2 refs
  rewired incl. the by-value `clicked.connect`. 2 mutation-proved tests for the golden's blind spots (cancel
  reverts spinner + no recompute; confirm surfaces status). open() 2,494→2,468; subscripts 422 (flat). Suite
  851→853; golden 31. RESEARCH_NOTEBOOK entry added.

- 2026-07-11 — **B2.73: `_mk_color_btn` (per-layer colour-picker button factory) → method + 2 tests.** Click
  opens QColorDialog and writes the chosen RGB back into `layer_display[layer][field]`, then re-applies; nested
  `_paint`/`_pick` kept nested. `_state` + `_ld_resyncers` + `central` seams (all already attrs). `[body-identity
  PROVED]`; 5 call sites rewired. 2 mutation-proved Qt-level tests (write-back on pick; no-op on cancel).
  open() 2,515→2,494 (**under 2,500**); subscripts 422 (flat). Suite 849→851; golden 31.

- 2026-07-11 — **B2.72: `_read_bf_arrays` (Qt-free brightfield-read half) → method + 2 tests.** imread →
  float32 grayscale (RGB channel-mean in float32) → overview → 2/98-percentile contrast → dict; worker-safe.
  `numpy`+`skimage.io.imread` in-method; `[body-identity PROVED]`; 3 refs rewired incl. the by-value
  `read_bf_arrays=` hand-off. 2 mutation-proved deterministic tests (float32 mean + percentiles; 2D-cast +
  degenerate widen). open() 2,536→2,515; subscripts 422 (flat). Suite 847→849; golden 31. RESEARCH_NOTEBOOK
  entry added (science-adjacent: the float32 BF image is the segmentation input).

- 2026-07-11 — **B2.71: `_apply_band_row_highlight` (instant selected-band row tint) → method + 2 tests.**
  Pure display: restyles only the row whose `band.index == selected_band`, no list rebuild. `_state` seam +
  `band_list`→`self._band_list` rewrite (already an attr). `[body-identity PROVED]`; 1 call site rewired. 2
  mutation-proved tests (only the selected row tinted; no-op without a band plan). open() 2,553→2,536;
  subscripts 422 (flat). Suite 845→847; golden 31.

- 2026-07-11 — **DUAL REVIEW of the B2.64–B2.70 cluster (`6d85eb8..HEAD`, two independent subagent personas).**
  Both agree the 7 conversions are body-identical + safe and `status_from_mask`/the gui-capture hash fix are
  correct (data-sci re-ran the pure suite + confirmed the golden re-bless touched only the object-array line).
  One real finding, both surfaced (dev sub-threshold, data-sci MAJOR + reproduced): the `d88582f` nucleus-status
  fix closes the annotate→exclude order but NOT the reverse — `_recompute_spatial_gates` keeps `no_nucleus`
  exclusions sticky even after a hand-drawn nucleus flips the cell's status, so an exclude→annotate cell stays
  dropped from acquisition + analysis. FLAGGED to Herb (task_68617e91) rather than auto-fixed: it changes
  acquisition membership (SCIENTIFIC-BEHAVIOUR — Herb confirms semantics first, per the twin task_365e4cfd) and
  the personas disagreed on severity. NIT (deferred): gui_capture object-array `default=str` would truncate a
  hypothetical nested-ndarray element (unexercised test-infra). Full synthesis in `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-11 — **B2.70: `_on_delete_nucleus` (delete the selected nucleus component) → method + 2 tests.**
  Erases `nucleus_sel_mask` from both `nucleus_mask` and the manual store, clears the selection, then
  `_resync_after_nuc_edit()` (which recomputes `nucleus_cell_status`). `_state` seam + `_np` in-method.
  `[body-identity PROVED]`; 1 call site rewired. 2 mutation-proved tests (erases from both masks + clears +
  resyncs; no-op with nothing selected). open() 2,571→2,553; subscripts 422 (flat). Suite 843→845; golden 31.
  **Completes the nucleus-edit family** (draw B2.61–63, select B2.68, delete B2.70). **Dual review now due.**

- 2026-07-11 — **B2.69: `_on_export_remaining` (batch "export all remaining bands") → method + 2 tests.** The
  batch loop that writes every not-yet-collected/exported band via `_export_one_band` (per-band writer, already
  golden-guarded). `_state` seam only. `[body-identity PROVED]`; 1 call site rewired. 2 mutation-proved tests
  of the selection filter (writes only remaining bands; requires a band plan). open() 2,587→2,571; subscripts
  422 (flat). Suite 841→843; golden 31.

- 2026-07-11 — **B2.68: `_select_nucleus_at` (click-to-select a nucleus component) → method + 3 tests.** Sets
  `nucleus_sel_mask` (the component a Redraw/Delete acts on) via `nucleus_edit.component_at`. `_state` seam +
  in-method import. `[body-identity PROVED]`; 1 call site rewired. 3 mutation-proved tests (select/clear-empty/
  clear-no-mask). open() 2,605→2,587; subscripts 422 (flat). Suite 838→841; golden 31.

- 2026-07-11 — **B2.67: `_click_landmark` (landmark-pixel placement) → method + 3 tests.** The click handler
  that records a landmark pixel for the image↔stage registration fit (acquisition coordinate calibration).
  `_state` seam + `plot`/`_lm_row_widgets` rewrites. `[body-identity PROVED]`; 1 call site rewired. 3
  mutation-proved behavioural tests (place-in-bounds; reject-out-of-bounds; double-click no-op). open()
  2,632→2,605; subscripts 422 (flat). Suite 835→838; golden 31.

- 2026-07-11 — **FIX (user-directed): manual nucleus edit now refreshes `nucleus_cell_status`.** Closes the
  dual-review MAJOR (a hand-drawn nucleus was ignored by "exclude cells with no nucleus"). New pure
  `nucleus_seg.status_from_mask` (overlap-based); `_resync_after_nuc_edit` recomputes status from the edited
  mask. 6 tests (4 pure + 2 integration/end-to-end), mutation-proved. Not a body-identity change — a
  deliberate science-behaviour fix (Herb confirmed semantics). subscripts 422 (flat); suite 829→835; golden
  31. task_365e4cfd resolved.

- 2026-07-10 — **B2.66: `_blank_roi` + `_auto_pick_blanks` (automatic blank-picking) → methods + 3 tests.**
  Auto-picks N blank acquisition targets via `targeting.pick_blank_pixels` inside the 4-corner ROI, replacing
  the set with fresh ids. `blank_spin` rewrite; numpy in-method. Both `[body-identity PROVED]`; 2 call sites
  rewired. 3 mutation-proved tests (valid run; requires segmentation; requires Blanks>0). open() 2,670→2,632;
  subscripts 422 (flat). Suite 826→829; golden 31.

- 2026-07-10 — **B2.65: `_place_or_remove_blank` + `_update_blank_count_label` (blank-spot placement) →
  methods + 4 tests.** Blanks = background-reference acquisition targets. Leaf-first; promoted `lbl_blank_count`;
  `plot`/`blank_spin` rewrites. Both `[body-identity PROVED]`; 7 call sites rewired. 4 mutation-proved
  behavioural tests (place/reject-on-cell/reject-at-cap/remove) using the real `blank_ids`. open() 2,715→2,670;
  subscripts 422 (flat). Suite 822→826; golden 31.

- 2026-07-10 — **B2.64: `_mk_slider` (layer-display slider factory) → method.** UI factory (QSlider + nested
  resync/changed closures reading/writing `_state["layer_display"]`). Display-only. `_state` seam +
  `_ld_resyncers` rewrite (already promoted). `[body-identity PROVED]`; 8 call sites rewired. open()
  2,735→2,715; subscripts 422 (flat). Suite 822; golden 31.

- 2026-07-10 — **Edit-family review MINOR FIXED: behavioural guards for the post-edit resync orchestrators.**
  `_resync_after_cell_edit` + `_resync_after_nuc_edit` (previously stubbed in every test) now have 4
  mutation-proved tests pinning their wiring (label rebuild, `_recompute_spatial_gates` call, overlay repaint,
  forced relabel). Test-only; suite 818→822; golden unaffected. The review's MAJOR (nucleus edit doesn't
  refresh `nucleus_cell_status`) stays FLAGGED to Herb (out of refactor scope). Duplication NIT deferred.

- 2026-07-10 — **B2.63: `_commit_nuc_draw` (hand-drawn-nucleus commit) → method + 3 tests — nucleus cluster
  COMPLETE.** The science parent: rasterizes the drawn polygon and paints it into the nucleus mask + manual
  mask (which drives nucleus↔cell status → the no-nucleus exclusion); redraw removes the selected component
  first. `_region_inprog` rewrite + `_state` seam + numpy/nucleus_edit in-method. `[body-identity PROVED]`;
  1 call site rewired. 3 mutation-proved behavioural tests (real rasterizer). open() 2,779→2,735; subscripts
  422 (flat). Suite 815→818; golden 31. **Manual cell/nucleus-edit family (B2.58–B2.63) complete → DUAL
  REVIEW due next.**

- 2026-07-10 — **B2.62: `_nuc_manual_store` + `_resync_after_nuc_edit` (nucleus leaves 3–4 of 5) → methods.**
  Lazy alloc of the (H,W) bool manual nucleus mask + the post-nucleus-edit display/relabel orchestrator.
  `_state` seam + numpy in-method. Both `[body-identity PROVED]`; 5 call sites rewired. open() 2,800→2,779;
  subscripts 422 (flat). Suite 815; golden 31. Leaf 5/5 `_commit_nuc_draw` (the science parent — paints the
  mask + recomputes nucleus↔cell status) is next, with a behavioural test.

- 2026-07-10 — **B2.61: `_nuc_mask_shape` + `_draw_nuc_selection` (nucleus cluster leaves 1–2 of 5) → methods.**
  The two independent leaves of the top cluster `_commit_nuc_draw` (5 closures / 90 L). Pure (H,W) helper +
  nucleus-selection contour display. `_state` seam + numpy in-method import; `_nuc_sel_item` rewrite. Both
  `[body-identity PROVED]`; 8 call sites rewired. open() 2,830→2,800; subscripts 422 (flat). Suite 815; golden
  31. Leaves 3–5 (`_nuc_manual_store`, `_resync_after_nuc_edit`, the science parent `_commit_nuc_draw`) remain.

- 2026-07-10 — **B2.60: `_commit_cell_draw` (manual cell-draw commit) → method + 3 tests.** Cell-editing
  family. Commits a hand-drawn cell to mosaic_cells (add or redraw) — a data-integrity write. `_region_inprog`
  rewrite + `_state` seam + `cell_edit` in-method import. `[body-identity PROVED]`; 1 call site rewired. 3
  mutation-proved behavioural tests using the real cell_edit geometry (new-cell append; <3 reject; redraw in
  place). open() 2,862→2,830; subscripts 422 (flat). Suite 812→815; golden 31.

- 2026-07-10 — **B2.59: `_commit_include_polygon` (include-region commit) → method + 3 tests.** The near-twin
  of the region commit (B2.57) the review flagged as duplication — now converted symmetrically. `_region_inprog`
  rewrite (shared buffer) + `_state` seam. `[body-identity PROVED]`; 1 call site rewired. 3 mutation-proved
  behavioural tests (append to include_polys / regate / log; <3 reject; de-dup); the outside_include gating is
  covered by the composition tests. open() 2,885→2,862; subscripts 422 (flat). Suite 809→812; golden 31.

- 2026-07-10 — **B2.58: `_draw_cell_selection` + `_resync_after_cell_edit` (cell-edit resync) → methods.**
  Depgraph-top 2-closure cluster, leaf-first. Display helper + the post-edit orchestrator (rebuild labels →
  invalidate cache → recompute gates → redraw). Promoted `_cell_sel_item`; `_state` seam. Both `[body-identity
  PROVED]`; 5 call sites rewired. Data-integrity-adjacent but pure orchestration (its science steps —
  outlines_to_labels + the gate recompute — are separately tested). open() 2,919→2,885; subscripts 422 (flat).
  Suite 809; golden 31.

- 2026-07-10 — **Region-review finding FIXED: `_recompute_spatial_gates` composition now tested.** The dual
  review's one real finding — the per-cell exclude composition (which decides the excluded set → acquisition
  + analysis) had no direct test, and a comment falsely claimed it was "separately tested." Added 2
  mutation-proved behavioural tests (region-over-include precedence, outside-include rule, manual/no_nucleus
  persistence, stale-reason recompute, idempotent re-include) and corrected the comment. Test-only; suite
  807→809; golden unaffected. Region-gate path now guarded end-to-end (primitive + composition + commit +
  audit).

- 2026-07-10 — **B2.57: `_commit_region_polygon` (region-gate commit) → method + 3 tests — region cluster
  COMPLETE.** The science parent (leaf 3/3): validates a drawn polygon, records it in `region_polys`, and
  re-gates cells via `_recompute_spatial_gates` (the gating math, unchanged/tested). `[body-identity PROVED]`;
  1 call site rewired. 3 mutation-proved behavioural tests (valid ≥3-vert appends+regates+logs; <3 rejected;
  double-click close-vertex dropped). open() 2,945→2,919; subscripts 422 (flat). Suite 804→807; golden 31.
  Revealed a parallel `_commit_include_polygon` (future cluster). **DUAL REVIEW of B2.55–B2.57 due next.**

- 2026-07-10 — **B2.56: `_append_region_log` (region-gate audit-trail writer) → method + test (leaf 2/3).**
  Second leaf of the region cluster. Clean leaf (helpers are module-level / already methods). `[body-identity
  PROVED]`; 4 call sites rewired. Added 2 mutation-proved behavioural tests of the written audit row (no
  golden drives a region draw). open() 2,966→2,945; subscripts 422 (flat). Suite 802→804; golden 31. Leaf 3/3
  `_commit_region_polygon` (the science parent that re-gates cells) is next.

- 2026-07-10 — **B2.55: `_redraw_region_inprog` (region-polygon in-progress redraw) → method (leaf 1/3).**
  First leaf of the top depgraph cluster (region-gate drawing). Display-only; promoted 3 shared drawing
  objects at creation (`_region_inprog` kept local — shared by ~14 closures). `[body-identity PROVED]`; 16
  call sites rewired. open() 2,972→2,966; subscripts 422 (flat). Suite 802; golden 31. Cluster leaves 2/3
  (`_append_region_log` audit-writer + `_commit_region_polygon` re-gater) remain — the parent may need a
  region-exclusion golden before conversion (the exclude_cell golden covers manual-click audit, not regions).

- 2026-07-10 — **DUAL REVIEW of the B2.50–B2.54 cluster → Finding 1 fixed.** Two personas (senior dev +
  data scientist), both verdict essentially clean, NO shipping bug, body-identity holds; the data scientist
  independently reproduced both goldens' SHA-256/values. One real gap: `_read_fl_arrays` (the FL-load
  pipeline whose intensity gates acquisition) was guarded only at the primitive level, not the wiring level.
  Fixed with 3 behavioural tests (multi-plane collapse by MAX with pre-collapse peaks; rotation applied;
  single-plane no-peaks), mutation-proved (mean-vs-max, drop-rotate). Test-only; suite 799→802; golden
  unaffected. Findings 2 (exclusion MagicMock-self wiring blind spot) & 4 (coverage golden symmetric) queued
  as guard-strength refinements (no bug); Finding 3 (unused `threading` import) a NIT. Full findings in
  `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-10 — **B2.54: `_export_remaining` (resume-collection point-list writer) → method.** The depgraph-top
  acquisition-file writer, unblocked by its golden. `_state` seam + `central`→`self._central` (already an
  instance attr) + `QFileDialog` in-method import. `[body-identity PROVED]`; 1 call site rewired.
  **File-level before/after:** the `export_remaining` golden pinned the written point list's SHA-256 on the
  pre-change closure (`69755a2`); re-running unblessed after the conversion re-writes the file and still
  matches → byte-identical acquisition output. open() 3,003→2,972 (below 3,000); subscripts 422 (flat). Suite
  799; golden 31. **Acquisition-writer pair (classify B2.52 + export B2.54) done + both golden-guarded.**

- 2026-07-10 — **`export_remaining` GUI-golden built — guards the resume-collection point-list writer.** New
  scenario drives the real "Export remaining targets…" button with the band-09 fixture in a partial-
  acquisition state (3/10 cells measured → 26 real remaining rows), pinning the WRITTEN file's SHA-256 + row
  count + remaining cell ids. **Mutation-proved against the real historical bug:** reverting the filter to
  "drop nothing" fails both the SHA test and the guard-the-guard (measured cells leak into output); a `cp`
  backup restored it. Guard-only, no production change; this is the pinned pre-change "before" for converting
  `_export_remaining` next. Full suite 799; full golden 29→30.

- 2026-07-10 — **B2.53: `_on_exclude_no_nucleus` (exclude no-nucleus cells) → method + first behavioural
  test.** Depgraph-top leaf. `_state` seam + already-promoted `_nuc_status` as a rewrite. `[body-identity
  PROVED]`; 1 call site rewired. The handler (which flips the `excluded` data-integrity flag → drops cells
  from all analysis) had no test; added two mock-`self` headless tests pinning no-nucleus→excluded,
  has-nucleus→untouched, already-excluded→reason-not-clobbered, and the no-op; mutation-proved both. open()
  3,028→3,003; subscripts 422 (flat). Suite 797→799; golden 29.

- 2026-07-10 — **B2.52: `_apply_scan_from_path` (Raman coverage classifier) → method.** The depgraph-top
  target, unblocked by the coverage golden. `_state` seam + the already-promoted `_cells_item`/`_blanks_item`
  as rewrites; `_np` → in-method import. `[body-identity PROVED]`; 2 call sites rewired. **Real before/after:**
  the `coverage` golden was blessed one commit earlier on the pre-change code, so re-running it unblessed
  (it re-derives `measured_ids` via the real button) and matching IS the byte-identical diff — the committed
  golden is the durable "before". open() 3,090→3,028; subscripts 422 (flat). Suite 797; golden 29.

- 2026-07-10 — **Coverage GUI-golden built (P3 line ~254, now `[~]`) — unblocks the top decomposition
  cluster.** New `coverage` scenario in `gui_capture.py`: loads Save_Session_21, points `point_list_path` at
  the band-09 fixture, patches the file dialog to the band-09 spectra export, clicks the real "Load Raman
  scan file…" button → the genuine `_apply_scan_from_path` → `_show_coverage_image`/`_render_cell_fills`/
  `_refresh_cov_counts` chain runs (previously exercised by NO golden — the label was only ever its
  `(no scan loaded)` default). Pins the measured/target ids + the coverage tally
  (`Measured: 10/10 (100%)`, `Segmented, not targeted: 5267`) — all real Save_Session_21 data, nothing
  synthesized. Blessed, re-ran unblessed to confirm it guards, **and mutation-proved** (corrupting the
  blessed tally fails the compare against the freshly-rendered real output). Guard-the-guard test asserts the
  classify actually ran. Full suite 797; full golden now 29 (was 27). This is the precondition for
  converting `_apply_scan_from_path` (depgraph top) with a real before/after — that conversion is the next
  increment. Left `[~]`: `_rerender_coverage` (excluded-cells toggle) still uncovered.

- 2026-07-10 — **B2.51: `_load_fl_async` + `_read_fl_arrays` (interactive FL loader) → methods.** 2-closure
  cluster converted leaf-first; `_flc`/`_np` → in-method imports; both `[body-identity PROVED]`. The Qt-free
  leaf `_read_fl_arrays` (tiff → single-stain max-collapse → rotate → validate) is genuinely golden-covered
  (restore loads FL synchronously through it). open() 3,142→3,090; subscripts 422 (flat). Suite 797; golden
  27. Notebook entry. **Logged blocker:** `_apply_scan_from_path` (depgraph top) derives acquisition
  coverage (`measured_ids`) so it needs the before/after + golden treatment, but is blocked until a paired
  session+scan fixture exists — that IS the unbuilt coverage-golden P3 below (line ~254); do that first.

- 2026-07-10 — **B2.50: `_on_rotate_fl` (interactive FL 90° rotate handler) → method.** Top of the depgraph
  ranking (yield/cost 15.5, leaf). One promotion `_flc` → in-method `import fl_channels as _flc` (module
  alias) so the nested worker resolves it; `_state` seam. `[body-identity PROVED]`; 1 call site rewired.
  open() 3,174→3,142; subscripts 422 (flat); MAX_FN_LINES 3294 (main() still longest). Suite 797; golden 27.
  Notebook entry (FL alignment is science-adjacent — honest calibration: the rotate *click* isn't
  golden-driven, body-identity is the guarantee; the golden covers the FL render path it feeds).

- 2026-07-10 — **DUAL REVIEW (FL-restore cluster + pilot deletion) → fixed a gate-wipe regression I
  introduced.** Two-persona review of `09b0005^..34fadf0` returned 3 confirmed / 0 refuted; #1 and #2 were
  the same bug. **The bug:** the pilot deletion dropped `art["built_from"] = scan` from `_build()`, but
  `_maybe_autobuild` still compared the scan PATH to `built_from` — which `_build_cells` only writes as a
  cells CONTENT TOKEN. Path != token is always true → every Explore re-entry on a scan-loaded session re-ran
  `_build_cells()`, clearing `_groups`/`_gated`/selection, i.e. silently resetting the FL gate that decides
  which cells reach the WITec point list. **Fix:** deleted the vestigial scan branch; scan-loaded sessions
  fall through to the idempotent cells-token guard, so unchanged-cells re-entry is a no-op and gating
  survives. Two AST guards in `test_explore_window.py` (no `scan_path` in the method; build guarded on
  `cells_content_token`), mutation-proven RED→GREEN. Suite 795; golden 27. Notebook entry.
  **Finding #3 (CLOSED, next commit):** added two headless behavioral tests for `_apply_fl_loaded`'s
  gate-drop (new FL drops readouts + id-keyed gates; restore preserves both), two-sided mutation-proven.
  All three review findings from the FL-restore cluster resolved. See `docs/planning/refactor/SESSION_LOG.md`.

- 2026-07-10 — **B2.49: `_restore_fl` (session FL-image restorer) → method — FL-restore CHAIN COMPLETE.**
  Zero promotions (only `_state` seam; `app_state` in-method). `[body-identity PROVED]`; 1 call site rewired.
  Restores FLState (rot/channel-names/orig-name) + re-applies the stack via
  `_apply_fl_loaded(clear_readouts=False)` so restored gates survive (byte-identical). Golden-covered.
  `open()` 3,198→3,174 (main 3,292 longest, ceiling 3,294); subscripts 422 (flat). Suite 793; golden 27.
  Notebook entry. **FL sub-cluster done: B2.43 `_refresh_fl_status`, B2.44 `_fl_lut`, B2.45 `_make_overview`,
  B2.46 `_show_fl_image`, B2.47 `_rebuild_fl_rows`, B2.48 `_apply_fl_loaded`, B2.49 `_restore_fl`. DUAL REVIEW
  DUE next.**

- 2026-07-10 — **B2.48: `_apply_fl_loaded` (main-thread FL loader) → method.** FL-chain parent (all deps now
  done). Carries FL-gate-integrity logic (drops stale readouts + id-keyed gates on a genuinely-new FL, since
  plane indices may map to different stains; session restore keeps its gates via `clear_readouts=False`) —
  preserved BYTE-IDENTICAL (`[body-identity PROVED]`). Promoted 2 buttons (`_btn_rotate_fl`,
  `_btn_compute_readouts`); 4 already promoted → rewrites. 3 call sites rewired. Golden-covered (session
  restore calls it). `open()` 3,238→3,198 (main 3,292 longest, ceiling 3,294); subscripts 422 (flat). Suite
  793; golden 27. Notebook entry. **Only `_restore_fl` left to close the FL-restore chain.**

- 2026-07-10 — **B2.47: `_rebuild_fl_rows` (FL channel-rows UI) → method.** FL-chain leaf. Promoted
  `_fl_rows_layout` (kept local, 5 uses); the 6 Qt widget classes (`QWidget`/`QHBoxLayout`/`QLabel`/
  `QComboBox`/`QPushButton`/`QLineEdit`) became an in-method import (never hoisted, preserves lazy startup);
  `_state` seam. `[body-identity PROVED]`; 1 call site rewired. UI-only (rebuilds channel-name/mode/gate
  rows), golden-covered. `open()` 3,267→3,238 (`main()` still longest at 3,292, ceiling holds 3,294);
  subscripts 422 (flat). Suite 793; golden 27. `_apply_fl_loaded`'s deps are now all converted → it's next.

- 2026-07-10 — **B2.46: `_show_fl_image` (FL overlay display) → method — and a MILESTONE: `open()` is no
  longer the longest function.** Rewrite-only (all 3 widgets `_fl_item`/`_fl_color_combo`/`_sld_fl_opacity`
  already promoted — a grep leading-underscore bug briefly hid that `_fl_item` was promoted; verified in
  source); `_np` in-method; `_state` seam. `[body-identity PROVED]`; 2 call sites rewired. Display-only
  (percentile FL overlay levels; no science), golden-covered. **`open()` 3,292→3,267 — now SHORTER than
  `napari_explorer.main()` (3,294), which is the new longest function / next god-method to shrink.**
  MAX_FN_LINES stays 3,294 (it tracks the longest = main now; the comment was updated). Subscripts 422
  (flat). Suite 793; golden 27. `open()` down 7,279→3,267 = **55% reduced** since the audit.

- 2026-07-10 — **B2.45: `_make_overview` (display downsample) → method.** FL-chain leaf. Pure helper (strided
  display-only downsample of a big mosaic; full-res array untouched, still drives analysis). Only free name
  `_np` → in-method numpy import; no state/widgets. `[body-identity PROVED]`; 2 call sites rewired. `open()`
  3,302→3,292; MAX_FN_LINES 3303→3294; subscripts 422 (flat). Suite 793; golden 27.

- 2026-07-10 — **B2.44: `_fl_lut` (FL colour-LUT builder) → method; `_FL_COLORS` lifted to module scope.** FL
  chain leaf. Per STEP-2, `_FL_COLORS` (a pure name→RGB colour map, used at 2 sites) was LIFTED to module
  scope (beside `_EXCL_PURPLE`/`_REGION_GREY`), not promoted to self; `_np` became an in-method numpy import.
  `[body-identity PROVED]`; 3 call sites rewired. Golden-covered (FL present → the LUT is applied on the FL
  render). Display-only, no science. `open()` 3,311→3,302; MAX_FN_LINES 3312→3303; subscripts 422 (flat).
  Suite 793; golden 27.

- 2026-07-10 — **Closed the last two dual-review hygiene nits (Herb-authorised).** (a) The three WITec-file
  reads that used the platform-default encoding (`point_list_cell_ids`, `remaining_point_list_rows`,
  `_apply_scan_from_path`'s header read) now pass `encoding="latin-1"`, matching the canonical
  `read_pointlist_result` — so a stray non-ASCII byte can never raise a decode error mid-parse. Behaviour is
  identical for today's ASCII files (fixture tests unchanged). (b) `.gitignore` now uses the nested
  `data/* → !data/targeting/ → data/targeting/* → !data/targeting/fixtures/` pattern so new files under the
  committed fixtures track automatically (a bare `!data/targeting/fixtures/` cannot re-include a path whose
  parent `data/` is excluded — verified: probe files inside track, other `data/` stays ignored). Suite 793;
  golden 27; open() 3,311 (flat); subscripts 422 (flat). **All dual-review findings from the acquisition
  cluster are now resolved.**

- 2026-07-10 — **DELETED the pilot area-scan Explore analysis (Herb-authorised).** `explore_window._parse_scan`
  + the `_build` scan branch (~100 L) + `pointlist_results.parse_area_scan` / `MultiPointScanError` (+ tests)
  removed. This was the ONLY single-spectrum-per-cell component — superseded by banded multi-point results,
  which handle cells with variable numbers of spectra (per-cell mean + retained per-point in
  `art["point_spectra"]`). `_build` now: banded results → build_from_band_results; else the cell/FL dot plot.
  **Kept deliberately:** the scan-COVERAGE overlay (`_apply_scan_from_path`) + `scan_path` save/restore — a
  separate live feature (tallies measured cell ids; fixed for `c{id}_p{k}` earlier today). Zero dangling
  refs; suite 796→793 (removed 3 parse_area_scan tests); golden 27; subscripts 437→422; open() 3,311 (flat,
  targeting_window untouched). Resolves the last dual-review deferral. Notebook entry.

- 2026-07-10 — **B2.43: `_refresh_fl_status` (FL status-label refresher) → method.** Resumed open()
  decomposition after the acquisition-fix cluster. Golden-covered leaf of the FL-restore chain (FL is present
  in the session, so it runs on load). Promoted `lbl_fl_status` (kept the local — used at 8 sites); converted
  with the `_state` seam + widget rewrite. `[body-identity PROVED]`; 4 call sites rewired. Display-only (shows
  FL channel count / dims), no science computation. `open()` 3,325→3,311; MAX_FN_LINES 3326→3312; subscripts
  437 (flat). Suite 796; golden 27.

- 2026-07-10 — **Resolved the deferred MAJOR: the last stale `cell_` regex (`explore_window._parse_scan`).**
  A naive regex fix would have been WORSE — the pilot reader assumes one spectrum per cell, so `c{id}_p{k}`
  multi-point columns would parse to DUPLICATE cell ids (silently wrong per-cell analysis). Instead extracted
  the reader to a tested pure `pointlist_results.parse_area_scan` (canonical parse_point_name; legacy
  `cell_{id}` still reads) that RAISES `MultiPointScanError` on the first repeated cell id — so a banded
  scan fails LOUDLY with a clear "load via band results" message instead of the old empty-view degradation.
  The closure is now a thin wrapper. **Legacy numeric output byte-identical** (nm→shift routed through
  `witec_nm_to_shift`, verified equal to the old inline formula). 5 tests (real fixture raises; legacy
  synthetic parses correctly + Raman-shift axis; duplicate raises), multi-point guard mutation-proved. This
  is the LAST live stale-regex instance — the acquisition parse-bug family is fully closed. `open()` 3,325
  (flat — targeting_window untouched); subscripts 437. Suite 793→796; golden 27. Notebook entry. Proper
  endgame (delete the pilot path per REMOVE-LATER) deferred — entangles with scan_path save/restore that
  coverage now uses; Herb's call.

- 2026-07-10 — **STEP-6 dual review of the acquisition-correctness cluster + fix of its worst finding.** Two
  personas, adversarial verification. **7 findings, all CONFIRMED, 0 refuted.** Fixed the MAJOR this
  increment: `test_each_cell_mean_equals_the_mean_of_its_points` was **VACUOUS** — `read_pointlist_result`
  returns a dict, the test iterated it as tuples, so `by_cell` stayed empty and the `assert_allclose` never
  ran (the "green certifies nothing" hazard, in my own test). Fixed (`.items()`, `len(by_cell)==10` +
  `>=2 sub-points` guards so it can't silently skip), **mutation-proved** it now catches a mean→sum
  regression. Also added 2 gate-prefix helper tests (`{group}c{id}_p{k}` — behaviour was already correct,
  now locked). Test-only; suite 791→793; golden unaffected. **Deferred as their own increments (logged):**
  (major) `explore_window._parse_scan` still has the stale regex — live-reachable, fails visibly (empty
  view, not silent-corruption); fix with parse_point_name or delete the pilot branch; (nit) WITec reads mix
  default vs latin-1 encoding; (nit) `data/` gitignore has no `!fixtures` negation so the tracked fixture is
  fragile to future edits.

- 2026-07-10 — **BUG FIX (sibling of the scan-coverage fix): "Export remaining targets" re-exported
  already-measured cells.** `_export_remaining` filtered the point list with the same stale
  `\s*cell[_]?0*(\d+)` regex that matches only legacy `cell_{id}` — so on the app's actual `c{id}_p{k}`
  point lists it dropped NOTHING and re-exported the whole list, sending the microscope back to re-measure
  done cells. Fixed with a pure `remaining_point_list_rows(path, measured_ids)` generator (canonical
  `parse_point_name`) in `pointlist_results.py`; `_export_remaining` writes exactly its rows. 3 real-fixture
  tests (2 measured → those 2 cells excluded, other 8 kept; nothing measured → all kept; CONTROL: old regex
  kept everything). Deliberate behavior change for c-format; legacy unchanged. `open()` 3,326→3,325;
  MAX_FN_LINES 3327→3326; subscripts 437. Suite 788→791; golden 27. **Last stale regex is in
  `explore_window._parse_scan` (REMOVE-LATER pilot code) → delete-or-fix decision logged.** Notebook entry.

- 2026-07-10 — **BUG FIX (found via the new real fixture): the scan-coverage view could not read a real
  WITec scan.** `_apply_scan_from_path` parsed scan headers + the point list with an inline
  `cell[_]?0*(\d+)` regex matching ONLY legacy `cell_{id}` names — but this app exports `c{id}_p{k}`
  (targeting_window 966/989/1496) and WITec returns the same, so a real scan found ZERO measured cells and
  the coverage view aborted with "no cell columns found." Dead for the current format; only legacy sessions
  worked. Fixed with canonical `parse_point_name`-based helpers `scan_measured_cell_ids` /
  `point_list_cell_ids` in `pointlist_results.py`; `_apply_scan_from_path` now calls them. 6 tests on the
  REAL fixture (header+point-list → the 10 real cells; a CONTROL proving the old regex returned empty;
  legacy `cell_739` regression; blanks/X-Axis skipped). Behavior deliberately changes (nothing→correct
  counts for c-format; unchanged for legacy). `open()` 3,332→3,326; MAX_FN_LINES 3333→3327; subscripts 437.
  Suite 783→788; golden 27. **`_export_remaining` has the identical stale regex → next increment.**
  RESEARCH_NOTEBOOK entry.

- 2026-07-10 — **P0/P3 UNBLOCKED: Herb provided the real WITec fixture; committed + proven.** The standing
  blocker on `data/targeting/fixtures/` is cleared. Downsampled the real band-09 export (18 MB → 663 KB,
  10 real cells, all 1024 wavenumbers, values unchanged — a faithful subset, NOT synthetic) + the matching
  point list, force-added past the `data/` gitignore. `test_band_fixture.py` (6 tests) exercises the REAL
  `read_pointlist_result` + `merge_band_results` on real data: parses to a 532 nm Raman-shift axis, groups
  37 points → 10 cells, per-cell mean matches the mean of its sub-points, first-wins seed de-dup. Ticked the
  fixture item. This unblocks three parked targets (`_load_band_result` runtime before/after, the
  `_apply_scan_from_path` conversion, the coverage-overlay golden). Test-only + data (no production change).
  Suite 777→783.

- 2026-07-10 — **B2.42: `_restore_params` (acquisition-parameter restorer) → method.** Golden-covered leaf of
  `_apply_session`. Restores the WITec acquisition settings (laser power, integration, accumulations,
  points-per-cell, pixel size, objective, focal tile, output CSV) into their widgets. All 9 widgets were
  ALREADY promoted (save-session work) → rewrite-only, no new promotions (promote-list ≠ rewrite-list).
  `[body-identity PROVED]`. **Round-trip golden proof:** save_session loads (runs _restore_params) then saves,
  and the fingerprint pins all 6 acq params — unchanged after refactor. `open()` 3,360→3,332; MAX_FN_LINES
  3361→3333; subscripts 437 (flat). Suite 777; golden 27. Notebook entry.

- 2026-07-10 — **B2.41: `_restore_landmarks` (pixel↔stage registration restorer) → method.** Golden-covered
  leaf of `_apply_session`. Acquisition-critical: landmarks map cell pixels → WITec stage coordinates. The one
  free name `_lmk` is the `landmarks` MODULE → handled as an in-method import, NOT a self-attr (a module never
  goes on self); verified no `self._lmk` leaked. `[body-identity PROVED]`. Golden-covered: the real session's
  `landmarks` are in the fingerprint, so the restorer runs during the golden and the registration is unchanged.
  `open()` 3,384→3,360; MAX_FN_LINES 3385→3361; subscripts 437 (flat). Suite 777; golden 27. Notebook entry.

- 2026-07-10 — **B2.40: `_restore_labels` (session segmentation/nucleus-mask restorer) → method.** Pivoted
  from the top depgraph targets (`_apply_scan_from_path` and `_export_remaining` are BOTH blocked — both
  need scan-derived state the golden session lacks; `_export_remaining` writes acquisition targets and is
  deterministic so it needs the strict proof, logged as blocked). Took a clean golden-covered leaf of the
  `_apply_session` cluster instead. `_restore_labels` restores the segmentation `labels` + `nucleus_mask` +
  `nucleus_manual_mask` on session load. **Zero promotions** (only `_state` seam + existing methods).
  `[body-identity PROVED]`. Golden-covered: the save_session golden loads the real session which carries all
  those masks (confirmed present in the fingerprint), so the restorer runs and the fingerprint is unchanged.
  `open()` 3,400→3,384; MAX_FN_LINES 3401→3385; subscripts 437 (flat). Suite 777; golden 27. Notebook entry.

- 2026-07-10 — **STEP-6 dual review of the B2.37–B2.39 decomposition cluster + its one actionable fix.**
  Two personas (dev + data-scientist), adversarial verification. **2 findings, both CONFIRMED, 0 refuted, 0
  defects in the converted code:** (1) `_restore_gates_and_overlays`'s unused `manifest/names/path` params
  are intentional uniform-dispatch symmetry shared by all 11 `_restore_*` siblings — no change (reviewer
  agreed); (2) `_load_band_result`'s science-critical band-merge WIRING (seed from existing band_results,
  reader-reuse of already-read spectra, measured_ids union) has no committed *runtime* test — real, but
  PRE-EXISTING (the closure had it) and fixture-blocked. Rather than defer entirely, added a STRUCTURAL
  (AST) wiring guard `test_band_load_wiring.py` (5 tests) that pins exactly the named regressions
  (seed=None/replace, dropped reader=, measured_ids overwrite) without needing the fixture; mutation-proved
  all three go red. Honest that it's structural, not behavioural — the fixture-backed runtime test is still
  the right follow-up. Test-only increment (production byte-identical, golden unaffected). Suite 772→777.

- 2026-07-10 — **B2.39: `_restore_gates_and_overlays` (session gate/overlay restorer) → method.** Top
  unblocked depgraph target (88 L, `_apply_scan_from_path` still blocked). Restores saved FL gates
  (sanitize + name→cid migrate), region/include polygons, blanks + monotonic id counter, layer-display,
  scale bar, nucleus status. Promoted 4 scale-bar widgets at their creation sites (`_chk_scalebar`, `_sb_um`,
  `_sb_thick`, `_sb_font`; `_btn_excl_nonuc` already promoted), then converted with all 5 + the `_state` seam.
  `[body-identity PROVED]`. **Science-adjacent (gates/exclusions) and GENUINELY golden-covered:** the
  save_session golden loads the real session, which carries gates/polys/blanks/scale_bar/nucleus_status
  (all confirmed present in the fingerprint), so every branch runs and the unchanged `artifacts.gates`
  fingerprint is the before/after proof. `open()` 3,485→3,400; MAX_FN_LINES 3486→3401; subscripts 437 (flat).
  Suite 772; golden 27. RESEARCH_NOTEBOOK entry added.

- 2026-07-10 — **B2.38: `_mk_row` (display-layer row builder) → method.** Skipped the top depgraph target
  `_apply_scan_from_path` (67 L, 16.8) — confirmed blocked the same way as `_load_band_result` (the golden
  session has no scan, `manifest["scan"]` null, so it is neither golden-covered nor fixture-backed; logged).
  Took the next unblocked: `_mk_row` (32 L, UI). Mechanical closure→method via `convert_closure`;
  `_ld_resyncers` was ALREADY promoted (self-attr at creation site) so it was a REWRITE not a new promotion
  (promote-list ≠ rewrite-list); `_state` seam applied through the two nested closures (`_on_vis`,
  `_resync_chk`) too. `[body-identity PROVED]`; 5 call sites rewired. **Golden-covered** — it builds the
  "Display layers" panel the Targeting Setup golden renders, so the golden IS the before/after. `open()`
  3,518→3,485; MAX_FN_LINES 3519→3486; subscripts 437 (flat). Suite 772; golden 27.

- 2026-07-10 — **B2.37: resumed decomposition — `_load_band_result` (the per-band WITec loader) → method.**
  Top depgraph yield/cost target (77 L). Mechanical closure→method via `convert_closure`: `cfg`→`self._cfg`,
  `_state` seam, module logger stays, one call site rewired. **`[body-identity PROVED]`.** It merges a band's
  spectra into the running Raman `band_results`, so it is science-touching — but a before/after golden was
  deliberately NOT added: it is driven only by the live "Load band result…" button (not the session-load
  path the golden exercises), blessing a scenario needs a real WITec per-band export the repo doesn't carry
  (standing blocker), and it writes `band_timestamps` from `datetime.now()` (nondeterministic), so a
  fingerprint would differ regardless. Guarantee = body-identity + dangling guard + self-attrs guard + the
  full golden confirming the app loads/renders the real session unchanged. `open()` 3,596→3,518;
  MAX_FN_LINES ratcheted 3598→3519; subscripts 437 (flat). Suite 772→772 (net; +0 tests, mechanical); golden 27.

- 2026-07-10 — **Dual-review follow-up (3 of 3, cluster CLEARED): integrity failures now surface as
  "refuse + explain" at both explore build sites.** `DataModelError`'s docstring promises the failure is
  surfaced as a red status; the worker-side ingest path did that (the `payload is Exception` branch), but
  the two MAIN-THREAD validate sites let it escape — in `_apply` (async, QueuedConnection slot) as an
  uncaught traceback, in `_build_cells` (sync) as a generic log with a half-updated panel. Both now catch
  `DataModelError` and set the same red status the worker path uses, stopping before drawing a scatter from
  data just declared inconsistent. Structural guard `test_validate_failure_is_caught_and_shown_not_left_to_escape`
  (AST: the validate is inside a try catching DataModelError whose handler sets `lbl_status`); mutation-proved
  (unwrap → red). Happy path unchanged (aligned data never raises) → golden identical. Suite 770→772; golden
  27. **All three STEP-6 dual-review findings are now fixed; the correctness cluster is clean.**

- 2026-07-10 — **Dual-review follow-up (2 of 3): the analysis seed is now one shared fact.** Every
  stochastic estimator on the analysis path — PCA + KMeans in `results_snapshot`, UMAP + t-SNE in
  `embedding_cache`, the live PCA + cluster-overlay KMeans in `napari_explorer` — carried its own literal
  `random_state=42`, coordinated only by coincidence. Since `cluster_kmeans3` (exported to results.csv) is
  KMeans on PCA coords, a future change to one literal would silently desync the exported label from the
  on-screen clustering. New `analysis_seed.ANALYSIS_SEED` is the single source of truth; all six call sites
  import it. Guard `test_analysis_seed.py`: AST-asserts no estimator is seeded with a bare literal, that
  every seeding module imports the shared symbol, and that the value is 42; mutation-proved (bare literal →
  red; value change → red). Value unchanged (42 everywhere), so the golden's `cluster_kmeans3` sha is
  identical — output-preserving by construction. Suite 762→770; golden 27. One review finding remains (the
  Raman+FL DataModelError-UX routing).

- 2026-07-10 — **Dual-review follow-up (1 of 3): a failed session load no longer steals the live session's
  key.** `read_session` advanced `_current_session_path` to the opening session at its very top (needed so
  the injected `results_embcache_path()` names the restored cache correctly) but never rolled it back — a
  corrupt-zip / missing-manifest failure left the key pointing at the session it could not open while the
  previously-loaded session was still live, so a later Results embedding read/write addressed the wrong
  session's cache file. Split `read_session` into a thin key-managing wrapper + `_read_session_impl` (body
  byte-unchanged, so no re-indent of 340 lines): the wrapper advances the key, and rolls it back if the read
  raises. Three tests (advance on success, roll back on failure, stay `nosession` on a failed first load);
  mutation-proved (drop the rollback → the failure tests go red). Correctness was always protected by the
  in-file fingerprint, so this fixes wasted recompute + a wrong-named cache file, not a miscompute. Suite
  759→762; golden 27. Two review findings remain (a Raman+FL DataModelError-UX gap; `_SEED` not shared).

- 2026-07-10 — **STEP-6 dual review of the 6-commit correctness cluster; fixed its most serious finding.**
  Two independent personas (senior dev + data scientist) reviewed the cluster (cache-scoping → PCA seed);
  every finding was adversarially verified against source before action. **6 findings: 5 CONFIRMED (1 major,
  2 minor, 2 nit), 1 correctly REFUTED** (a `_state`-mutation docstring claim, refuted on this codebase's
  `_state` convention). Fixed the MAJOR this increment: the two P0 integrity-choke-point tests only
  string-grepped `validate_or_raise`'s PRESENCE (`inspect.getsource`), not its PLACEMENT — a regression
  moving the call above the `art["fl"]` population would validate empty art and pass every test — and the
  header comment falsely claimed the GUI golden proves the loud-failure behaviour (no committed golden
  injects a mis-sized FL; my earlier one-off mutation did, but that is not a regression test). Replaced both
  with AST **placement guards** (validate must come after the FL population); mutation-proved (move the call
  up → red, where the old grep stayed green). Corrected that comment and the two choke-point comments that
  overclaimed "reorders" (finding #3; validate checks length+keys, not order). Suite 759; golden 27.
  Remaining confirmed findings logged as their own increments (SESSION_LOG): a minor DataModelError-UX gap
  at the Raman+FL join, a `_SEED`-not-shared nit, and a session_io stale-key-on-failed-load nit.

- 2026-07-10 — **P3 DONE: the Results PCA is bit-reproducible; three silent science failures made loud.**
  Swept for the failure shape behind yesterday's `subtract_background` bug (analysis value treated as
  cosmetic) and found its cousin: `results_snapshot.compute_snapshot` built `PCA` with NO `random_state`
  while its docstring claimed "deterministic (PCA + KMeans random_state=42)" — only KMeans was seeded. At
  this app's shapes sklearn picks the randomized SVD solver, so identical input moved PC1/PC2 by ~6e-15, and
  `cluster_kmeans3` (a per-cell label exported to results.csv) is derived from those coords. Seeded both PCA
  sites via a `_SEED` constant; fixed the docstring; **and made the three `except: pass` blocks (PCA,
  KMeans, band join) into warnings** — a failed embedding no longer silently drops an exported column.
  Proved reproducible by construction (10 seeded reruns bit-identical; guard-the-guard asserts an UNSEEDED
  PCA on the 600×120 fixture genuinely diverges, so a too-small fixture can't give a false pass;
  mutation-tested). Golden's pinned `cluster_kmeans3` sha unchanged — on this dataset unseeded happened to
  land the same labels, which is the luck seeding removes. Residual ~1e-15 is BLAS reduction order
  (cross-machine, not RNG); documented in code, not left as a checklist promise. Suite 753→759; golden 27.
  Checklist 2→3 ticked.

- 2026-07-10 — **Fixed the real bug the log-grading review uncovered: a cosmetic failure could silently
  change the background subtraction of every spectrum.** `subtract_background` — the flag deciding whether
  the mean blank spectrum is subtracted from every cell's Raman spectrum, folded into the Explore analysis
  build signature — was assigned in ONE place, at the bottom of the display-restore `try`, beneath ~35
  widget calls that can raise. Any of them throwing skipped it; the handler logged what read as a cosmetic
  hiccup; the session rebuilt its analysis with the wrong preprocessing. **Root cause was a lying name:** the
  flag lives in `DisplayState`, whose docstring read "Display-only state: never touches the data or the
  coordinate math." Extracted `TargetingWindow._restore_display_settings` (`_restore_display` 203→159 L); the
  flag is now restored BEFORE the `try`, and an unparseable block leaves it alone and says so rather than
  silently defaulting. Corrected the `DisplayState` docstring. **Proved the GUI golden is blind to this:** it
  pins `subtract_background: false`, which is the default, so with the bug reintroduced the full
  `save_session` golden still passed while 3 of 4 new tests went red. New `src/test_display_restore.py` uses
  a value distinct from the default, forces the widget failure on the real method, asserts the control (the
  display try really did fail), and structurally pins the assignment outside the guarded region. Suite
  737→753; golden 27.

- 2026-07-10 — **Found and corrected a FALSE TICK, then did the work.** `[x] Adopt app_logging … convert the
  182 print()s` was ticked while **128 library-path prints remained**; `app_logging`'s own docstring says it
  never mass-rewrote them. The checklist is this loop's ground truth, so a lying box outranks a code lift.
  Converted all **57** prints on the GUI app path to graded logger calls (37 debug / 2 info / 14 warning /
  4 error), proving each message expression byte-identical. Levels were graded per site and then
  **adversarially audited in both directions**; the under-grading auditor found one real defect
  (`[session] display restore skipped` guards the sole restore of `subtract_background`, a Raman analysis
  flag — cosmetic → `warning`), which I confirmed first-hand before accepting. Two hazards a sweep would
  have shipped: a `NameError` in `_t_mark` reachable only under `RAMAN_STARTUP_TIMING`, and the silent loss
  of all 37 `debug` diagnostics from `app_log.txt` (root level is INFO) → added `RAMAN_LOG_LEVEL`. New guard
  `test_no_bare_prints.py`, mutation-proved on all three of its guarantees. Box **stays `[ ]`**: 90
  library-path prints remain in dual-use pipeline modules, ratcheted. Suite 721→737; golden 27.

- 2026-07-10 — **Tooling: the refactor toolchain now targets all THREE god-methods, not one.** Audit risk #1
  names `targeting_window.open()` (halved: 7,279→3,598), `explore_window.open()` (2,036 L / 70 closures) and
  `napari_explorer.main()` (3,276 L / 46 closures) — and the tooling was pinned to the first by a module
  constant (`SRC`, `PATH`) and a hardcoded class name (`"TargetingWindow"`). `depgraph.py --file=…` and
  `convert_closure.convert(..., path=…)` now retarget; the builder anchor is asserted so pointing at a module
  without one fails loudly instead of inserting a method somewhere arbitrary; `napari_explorer` uses `main`
  as its builder. **Default behaviour is unchanged** (regression-checked: the targeting_window ranking is
  identical). Six tests pin the retargeting, including that a corrupted conversion on a retargeted file is
  still aborted by the body-identity check. **Found an ordering bug in my own change** — `_build()` read
  `SRC` before `--file=` was parsed, so the flag would have silently analysed the default module while
  printing results as the requested one (the same trap as `read_session` recording the session before asking
  for a per-session path). Dry-run proved on a real `explore_window` closure. Suite 715→721; golden 27; no
  production code changed. **First look at the new targets:** `napari_explorer._build_ask_widget` is 816
  lines / 3 closures (yield-cost 81.6); `explore_window._parse_scan` is top-ranked but carries a
  `REMOVE-LATER` marker — investigate for deletion, do not convert.

- 2026-07-10 — **P0: integrity now ENFORCED where a Raman row meets a fluorescence value.** Herb asked for
  bigger-ticket work, so: the audit's "highest-consequence silent-correctness path". `validate_or_raise` was
  called in exactly ONE place (`analysis_ingest`), but `art` is built at **two more sites** — both in
  `explore_window`, both the places FL is actually joined onto the cells — and neither validated anything.
  Both now do. A mis-sized or mis-keyed FL column raises `DataModelError` naming its site instead of
  scattering 6,422 spectra against 6,421 readouts. **Mutation-proved in the running app:** drop one FL row →
  the session load fails loudly; the dangling-globals and `self._x` guards stay green. **Also found the
  roadmap's premise stale:** FL *already* aligns to obs order by construction at both builders (one iterates
  a single `cells` list for ids and FL; the other joins by cell id into spectra row order) — verified by
  reading them. **Box stays `[ ]`:** `validate()` compares lengths and keys, so a *reordering* is still
  undetectable, pinned by `test_validate_does_NOT_catch_a_reordered_fl_channel`. Catching that needs
  id-keyed FL storage = the AnnData/`obs` migration (P2); the item is rewritten to say exactly that. The
  metrics guard also caught my explanatory comments containing literal `art["fl"]` (the subscript counter
  counts comments) — reworded rather than raised the ceiling. Suite 710→715; golden 27.

- 2026-07-10 — **P0 COMPLETE (first substantive tick): the Results embedding cache is now per session.**
  Pivoted off display-closure conversion — the last several increments carried near-zero risk — onto the P0
  list. The correctness half (full-array fingerprint) landed this morning; the hygiene half lands now: the
  cache file is named `results_embeddings_cache_<session_key>.npz`, keyed by a stable hash of the session's
  absolute path, set by `read_session` **before** the path is first requested. Previously every session
  overwrote ONE project-wide file and a session with no cache inherited the previous one's. **Deliberately
  keyed the FILENAME rather than moving it to the session scratch dir** (this item's own suggestion): the
  scratch dir dies at process exit, and the cache exists so a 5–30 s fit survives to the next open of the
  same session. Six tests; mutation-proved (collapse the key → the "B inherits A" test fails); the
  `save_session` golden independently proves the load→save round-trip still finds it
  (`results_emb_path: <present>`). Also fixed a docstring that claimed "session-scoped" while the path was
  global. Suite 704→710; golden 27. Checklist: 2→3 ticked.

- 2026-07-10 — **Tooling: `tools/refactor/promote.py` — the `self._x = x` inserter, correct by
  construction.** Four hand-rolled attempts each broke on a different shape: multi-line constructor (B2.21),
  conditional `try/except` binding (B2.29), compound line / `col_offset` (B2.31), end-line indent (B2.36).
  One rule covers all four — **indent from the statement's FIRST line, insert after its LAST**, where "the
  statement" is the enclosing `Try` when the binding is conditional. It also **refuses** what it cannot prove
  safe: a name bound on only ONE branch of a `try/except` (which would give `self._x` undefined on the other
  path — an AttributeError `test_self_attrs_exist` structurally cannot catch), and a name REBOUND more than
  once (the identity seam only holds for a single binding mutated in place). A `scope="open"` parameter keeps
  the rebind check from tripping on an unrelated local of the same name in another method — a phantom refusal
  found by replaying the real file. **Validated by replaying history: it independently reproduces all 23
  hand-written promotions, exactly, line for line**, and refuses the genuinely rebound locals (`_row`,
  `done`). New `src/test_promote.py` (14 tests) pins every trap and both refusals. Suite 690→704 passed;
  golden 27; no production code changed.

- 2026-07-10 — **Decomposition B2.36** (Phase B): converted the six OVERLAY leaves of
  `_restore_gates_and_overlays` — `_resync_layer_panel`, `_refresh_blank_overlay`, `_redraw_include_polys`,
  `_redraw_region_polys`, `_place_scalebar_text`, `_refresh_scale_bar`; +6 promotions. All
  `[body-identity PROVED]`. `open()` 3693→3598. **Mutation-testing measured a harness limitation** (new P3
  item): drawing the scale bar 10% too long passes BOTH goldens, because the image golden's tolerances are
  global (`TOL_MEAN` over the whole panel; `TOL_FRAC_GT25` allows ~0.1% of pixels). A localized overlay
  change of ~84 pixels is invisible. This qualifies every "the image golden guards it" claim: it holds for
  changes that move a large fraction of the panel (view flip, BF levels — both caught), not for small
  overlays. The scale bar's maths is unit-tested; its drawing is not. Subscripts 437; suite 690; golden 27.

- 2026-07-10 — **Decomposition B2.35** (Phase B): converted `_restore_cells` — the session-restore step that
  reinstates the segmented cell list and migrates any pre-Phase-2 name-keyed per-cell FL readouts to the
  stable channel id. Zero promotions (pure `_state`). `[body-identity PROVED]`. Its output is the cell set
  that gating and export operate on, and it is pinned by TWO goldens blessed before this change:
  `save_session` (bundled artifacts) and `compute_readouts` (6,422 per-cell FL readouts). Mutation-proved:
  silently dropping ONE restored cell (6422→6421) leaves both structural guards green and fails both goldens.
  `open()` 3727→3693; subscripts 437; suite 690 passed; golden 27 passed.

- 2026-07-10 — **Decomposition B2.34** (Phase B): converted `_restore_display` (204 L) — the session-restore
  step that pushes the stored display dict (B/C per layer, FL colour + opacity, view flip/rotate, layer
  visibility, band overlay, flat-field settings) back onto the widgets and plot items. +3 promotions
  (`btn_flip_h`, `btn_flip_v`, `lbl_fb_status`). `[body-identity PROVED]`. **`open()` 3929 → 3727 — the
  largest single drop of the whole decomposition** (7,279 → 3,727 since the audit). Proof: the static-tour
  image + tree goldens are exactly this method's output and were blessed long before the change, so running
  them unblessed is a genuine before/after. Mutation-proved: dropping the restored horizontal mirror
  (`view_flip_h`, which this session has set) leaves both structural guards green and fails the image golden.
  Noted: the tree golden records a button's TEXT, not its checked state, so it did not catch it — only the
  image did. Subscripts 437; suite 690 passed; golden 27 passed.

- 2026-07-10 — **Decomposition B2.33** (Phase B): converted the eight DISPLAY leaves of `_restore_display` —
  `_bc_target`, `_levels_for`, `_apply_levels`, `_apply_bc`, `_on_bc_target_changed`, `_on_toggle_layers`,
  `_apply_view_flip`, `_apply_view_rot`; +4 promotions. All `[body-identity PROVED]`. Applied the B2.31
  lesson up front: one shared `ATTRS` rewrite map covering every free var that is already an attribute
  (`_bc_vals`, `_bf_item`, `_bf_detail`, `plot`, `tgl_bf`, `tgl_fl`), not just the ones needing promotion —
  no repeat of the bare-name bug. `_apply_view_flip` only calls `vb.invertX/invertY`, so click→data mapping
  is untouched. **Mutation-testing measured a real coverage boundary** (see the new P3 item): a 10% level
  error on the BF path fails the image golden; the same error confined to the FL layer passes both goldens,
  because FL renders at 38% opacity and stays under `TOL_MEAN`. Display-only — FL readouts come from the raw
  plane. `open()` 3990→3929; subscripts 437; suite 690 passed; golden 27 passed.

- 2026-07-10 — **Decomposition B2.32** (Phase B): converted `_load_band_results`, the BULK WITec loader
  (merge → activate via `_set_band_results` → persist `merged_per_cell_spectra.npz` → report). Zero
  promotions. **`open()` 4027 → 3990 — below four thousand**, from 7,279 at the audit. Not blocked like its
  per-band sibling: the existing `set_band_results` golden already DRIVES it, and that golden was **blessed
  at `1b84065`, before this conversion existed** — so running it unblessed is a comparison against a
  fingerprint committed earlier, i.e. a real before/after without a worktree. Passes unchanged (spectra
  `6abb75ba…`, token `bandresults:live:1:2051`). Mutation-proved: replacing `self._set_band_results(res)`
  with `pass` — a loader that merges, writes the npz, reports success, and silently never activates the
  result — leaves both structural guards green and fails only the golden. Suite 690 passed; golden 27.

- 2026-07-10 — **Dual-review fix: a pasted stage coordinate could silently lose its minus sign.** Persona A
  (senior dev) verified all 13 promotions, the 2-cycle break, import shadowing and the checker fix — no
  findings. Persona B (data scientist) asked what happens on a *paste*, and found `_lm_num`'s regex matches
  only ASCII `-` and `.`: **`−636.1` (U+2212, what every UI/PDF/spreadsheet emits) parsed as `+636.1`** —
  a 1,272 µm landmark error; `8280,9` → `8280.0`; `1,234.5` → `234.5`; `3.2e3` → `3.2`. Reproduced every
  case first-hand. These are the input to the pixel↔stage fit behind every acquisition target, and a
  *small* error (0.9 µm) sits below every threshold, is absorbed by least-squares, and biases every exported
  target while the reported RMS looks healthy. **Fixed by refusing, not guessing:** ambiguous text now
  returns `None`, which `_lm_stage_from_fields` already maps to "drop this landmark" — visible in the table.
  Unicode minus / en dash / em dash / hyphen normalised so a negative keeps its sign. Six new tests, one per
  hazard; the old `assert _lm_num("1,234") == 1.0` (self-described as "documents (not endorses)") is now
  inverted. Mutation-proved. Pre-existing bug, not a refactor regression. Suite 685→690; golden 27; `open()`
  untouched. **Notebook records that existing sessions with pasted negative coordinates should be
  re-checked.** Also logged B's second finding as a new P3 item: the transform guards are opt-in
  (`RAMAN_GUI_GOLDEN=1`), not continuous CI.

- 2026-07-10 — **Decomposition B2.31** (Phase B): **CLOSED the landmark cluster** — `_update_corner_ui`,
  `_arm_landmark`, `_delete_landmark`, `_rebuild_landmark_table` (105 L). Contains a 2-CYCLE
  (`_delete_landmark` ⇄ `_rebuild_landmark_table`) broken by a forward `self.`-rewrite. +2 promotions.
  All four `[body-identity PROVED]`. **Two guards each caught a real mistake:** (1) the checker itself
  refused to certify `_rebuild_landmark_table` because it nests a documented handler whose docstring
  re-indents — a checker bug, fixed at the cause in `body_identity.py` (normalize EVERY docstring in the
  subtree) with two new pinned tests (nested reflow accepted; a real nested change still rejected);
  (2) the dangling-globals guard then caught `_update_corner_ui` referencing `_lm_row_widgets` as a bare
  name. **Lesson: the promote-list is not the rewrite-list** — a free var already promoted by an earlier
  increment still must be passed as a rewrite. `open()` 4169→**4027**; subscripts 437; suite 683→685 passed;
  golden 27 passed. A STEP-6 dual review of this cluster is due next.

- 2026-07-10 — **Decomposition B2.30** (Phase B): converted `_refresh_fit_accuracy` — it recomputes the
  pixel↔stage similarity fit from the placed landmarks and reports RMS (µm and px), worst residual, landmark
  count, and each row's residual. **This is the transform behind every acquisition coordinate.** +2
  promotions (`lbl_fit_accuracy`, `_lm_row_widgets` — verified mutate-in-place, never rebound).
  `[body-identity PROVED]`. The `Fit RMS: 2.21 µm (2.9 px) over 40 landmarks; worst 4.17 µm` line in the
  `targeting_setup` tree golden is its output — **pinned, but never before tested**. Now mutation-proved:
  inflating the reported RMS by 5% (a subtly mis-scaled transform) leaves the dangling-globals and `self._x`
  guards green and fails only the tree golden. The ratchet also caught a stale ceiling guess (4172 vs the
  true 4169). `open()` 4241→4169; subscripts 437; suite 683 passed; golden 27 passed.

- 2026-07-10 — **Decomposition B2.29** (Phase B): converted `_redraw_corners` (draws the landmark corner
  markers and the dashed hull boundary); +2 promotions. **Resolved the question B2.28 deliberately left
  open:** `_polygon_item`'s binding is conditional (a `try/except` guarding a pyqtgraph quirk) but it is
  assigned in BOTH branches — the item, or `None` — so it is always defined. The promotion therefore goes
  after the whole `try/except` statement, not inside a branch. Worth the check: an unbound `self._polygon_item`
  would be an AttributeError that `test_self_attrs_exist` **cannot** see, since it looks for a static
  assignment, which exists either way. `[body-identity PROVED]`. `open()` 4263→4241; subscripts 437;
  suite 683 passed; golden 27 passed.

- 2026-07-10 — **Decomposition B2.28** (Phase B): four more leaves of the `_rebuild_landmark_table` cluster —
  `_lm_stage_from_fields` (parses a landmark's stage coords from its two text fields),
  `_update_err_circle` / `_update_laser_circle` (draw the fit-error and laser-spot circles), and
  `_refresh_laser_label` (writes the `532 nm spot Ø …` string the tree golden pins). +3 promotions
  (`_err_circle`, `_laser_circle`, `lbl_laser_spot`); `_update_laser_circle` was unblocked by B2.27. All four
  `[body-identity PROVED]` by the self-verifying converter. `open()` 4295→4263; subscripts 437; suite 683
  passed; golden 27 passed.

- 2026-07-10 — **Decomposition B2.27** (Phase B): converted the pure laser-spot physics leaves of the
  `_rebuild_landmark_table` cluster — `_laser_na`, `_laser_spot_diam_um` (1.22·λ/NA), `_laser_spot_radius_px`;
  +2 promotions (`na_edit`, `_laser_nm`). Taken because the two higher-ranked clusters (`_load_band_result`,
  `_apply_scan_from_path`) are the logged fixture blockers. All three `[body-identity PROVED]` by the
  self-verifying converter. **Coverage checked, not assumed:** the `targeting_setup` tree golden pins the
  literal `532 nm spot Ø 1.30 µm  (1.7 px)`, which reconciles with the physics (1.22×0.532/0.50 = 1.298 µm;
  1.30 µm ÷ 0.765 µm/px = 1.7 px). Mutation-proved: binding `self._laser_nm` to 405 nm — a wrong excitation
  wavelength that would rescale every reported spot size — leaves the dangling-globals and `self._x` guards
  green and fails only the tree golden. `open()` 4313→4295; subscripts 437; suite 683 passed; golden 27 passed.

- 2026-07-10 — **Decomposition B2.26** (Phase B): converted `_set_band_results` — the ingest that makes a
  `MergedResult` the **ACTIVE Raman analysis source** (stores it, bumps the generation counter, mints
  Explore's rebuild token). Blocked from a normal proof by the missing WITec fixture, so the driver clicks
  the **real** "Load band results…" button and injects the session's **own real MergedResult** (read from its
  own `band_results.npz`) at the `merge_band_results` parser boundary — nothing fabricated, the spectra are
  the genuinely acquired ones. **Byte-identical** before/after: gen 0→1, token `bandresults:live:1:2051`,
  spectra (2051×1024) `6abb75ba…`, 2,051 point-spectra `3a9c2040…`. That spectra hash independently matches
  what the `save_session` golden pins for the same npz — two code paths, two fingerprint helpers, one number.
  New permanent `set_band_results` golden; mutation-proved by dropping the `+1` from the generation counter,
  which is exactly the stale-token bug the docstring warns about (Explore would keep showing the previous
  session's spectra): structural guards stay green, only this golden fails. **Not exercised:** the WITec
  parsing branch (injected away; `test_pointlist_results.py` covers it, 25 tests). `open()` 4338→4313;
  subscripts 437; suite 683 passed; golden 25→27 passed.

- 2026-07-10 — **Blocker logged (no code change): `_load_band_result` cannot get a real-data proof.** It is
  the top depgraph cluster and it IS science — its leaf `_set_band_results` makes a result the *active
  merged Raman analysis source*. But it parses a raw **WITec export**, and `data/` holds zero `.csv`/`.txt`
  files; the session bundles the already-merged npz, not the exports it came from. Driving the real button
  on real data is therefore impossible, and synthesizing a WITec file would fabricate domain values to
  manufacture a green proof. `_apply_scan_from_path` is blocked identically (no `scan.csv`). Recorded in
  `docs/planning/refactor/SESSION_LOG.md` with a resolution path; a new checklist item asks for
  `data/targeting/fixtures/` (one WITec export + one scan CSV), which would close **three** verification
  gaps at once. Next iteration takes the unblocked half: convert `_set_band_results` alone and prove it by
  re-ingesting the session's own real `MergedResult`.

- 2026-07-10 — **Decomposition B2.25** (Phase B): converted the manual-exclusion chain —
  `_ensure_exclusion_log`, `_append_exclusion_log`, `_toggle_cell_exclusion`. Zero widget promotions, one
  in-method import. **The exclusions audit trail PROVED byte-identical**: a driver fires a real
  `sigMouseClicked` through the real `CanvasClickDispatcher` at cell 34 on the real session, on a worktree
  at the pre-change commit and on the converted tree — same excluded set (1138→1139), same audit row
  (`34, 3415.8, 1160.9, 5831, excluded, manual, false`), same rows-hash `8898201b…` (timestamp/user dropped
  as inherently volatile). New permanent `exclude_cell` golden pins that hash; blessed, re-run unblessed,
  and mutation-proved (reason `manual`→`auto`, an audit trail that lies: structural guards stay green, only
  this golden fails). **`test_self_attrs_exist` earned its keep**: my first attempt rewrote the module alias
  `_elog` to `self._elog`, which nothing assigns — the dangling-globals guard passed and only the `self._x`
  guard caught it, naming the exact line. `open()` 4447→4338; subscripts 437; suite 683 passed;
  golden 23→25 passed.

- 2026-07-10 — **Tooling: closure→method conversions now self-verify.** Every Phase-B increment claims "AST
  body-identical", and three times the CHECK was wrong while the code was right (omitted `_state`;
  un-promoted a sibling a previous increment had already `self.`-prefixed; docstring re-indentation). Root
  cause: I hand-rebuilt the un-promote map each time. Fixed at the cause — `convert()` now snapshots the
  source **immediately before its own edit** (so the baseline already holds every earlier increment's
  rewrites and none of this one's) and calls the new `tools/refactor/body_identity.py` with its OWN
  `rewrites` + `imports`. Nothing is reconstructed by hand; a corrupted conversion raises `BodyDiffers` and
  prints the differing AST node. Proved end-to-end on the real file: a faithful conversion of
  `_ensure_exclusion_log` prints `[body-identity PROVED]`; corrupting one written token aborts it. New
  `src/test_body_identity.py` (10 tests) pins accept AND reject, including the three historical false
  positives. Suite 673→683 passed; no production code changed.

- 2026-07-10 — **Decomposition B2.24** (Phase B): converted the four DISPLAY leaves of the
  `_toggle_cell_exclusion` cluster — `_render_cell_fills`, `_refresh_cov_counts`, `_show_coverage_image`,
  `_rerender_coverage`; +2 widget promotions. All AST-proved body-identical. Split leaf-first because the
  cluster's parent writes the **exclusions audit trail** (data integrity), which needs a real before/after;
  shrinking it first de-risks that step. **Coverage checked, not assumed:** the real session carries no
  `scan.csv`, so none of these four actually run under the golden — the `(no scan loaded)` label in the tree
  golden is the constructor default. Guarded here only by body-identity + the dangling-globals and `self._x`
  guards; logged as a new P3 item rather than claimed as covered. `open()` 4518→4447; subscripts 437;
  suite 673 passed; golden 23 passed.

- 2026-07-10 — **Dual-review follow-up (nuclei cluster): two false claims in the record, corrected.**
  Persona A (senior dev) independently re-verified every promotion, the `_NucSegSignals` class-object
  promotion, the constant lift, that `import nucleus_seg as _nuc` is not orphaned, and even re-derived
  `open()` = 4518 — no findings. Persona B (data scientist) found that **my notebook lied twice**, and both
  were verified first-hand before fixing: (1) I claimed the golden "exercises … per-cell coverage status" —
  it does not; `nucleus_cell_status` is `null` in `save_session_fingerprint.json`, and the real guard is
  `test_nucleus_seg.py::test_coverage_two_pass_*`, which predate this refactor. (2) I justified skipping the
  before/after as "inherent to a nondeterministic model" — too strong: `segment_nuclei_prob` runs `.eval()`
  under `no_grad()`, so on CPU the forward is bit-deterministic and the GPU case is controllable with the
  standard flags. The decision to skip stands, but for the honest reason (feasible, low-value, costly), not
  an imagined impossibility. Notebook + session log corrected; the two genuine gaps B named (nothing pins
  the labels/cids/thresholds handoff into `coverage_two_pass`; the no-cells fallback is untested; no seeding
  in `nucleus_seg`) are now a P3 roadmap item. Docs only — no production code changed.

- 2026-07-10 — **Decomposition B2.23** (Phase B): converted `_on_segment_nuclei` — the aiSEGcell nucleus
  segmentation handler, and the last node of that cluster. +3 promotions, including the nested
  **`_NucSegSignals` CLASS object** promoted to an instance attribute at its definition site rather than
  lifted to module scope (which would force an eager `qtpy` import and undo the lazy-startup work) or moved
  into the method (which would rebuild the class per click). Constructed once in `open()`, read as
  `self._NucSegSignals`. AST-proved body-identical. **NONDETERMINISTIC (torch inference): no before/after
  re-run was performed, and that is recorded rather than papered over** — a comparison that appeared to pass
  would license a false claim. Guarded instead by body-identity + the dangling-globals and `self._x` guards
  + the golden render of the loaded session (whose stored nucleus mask drives the overlay/outlines/coverage
  this feeds). The ratchet also caught a typo: I set the ceiling to 4516 when `open()` was 4518, and
  `test_longest_function_does_not_grow` failed — the B2.13 stale-ceiling bug in miniature, caught this time.
  `open()` 4632→4518 (7279→4518 since the audit); subscripts 437; suite 673 passed; golden 23 passed.

- 2026-07-10 — **Decomposition B2.22** (Phase B): converted `_apply_layer_display` — the single source of
  truth pushing `_state["layer_display"]` (visibility / opacity / colour / thickness / size) onto every
  controlled plot item; **15 call sites rewired**. +3 promotions (`_coverage_item`, `_nuc_sel_item`, and
  `_cell_fill_items` — a mutate-in-place dict) and 2 pure colour constants (`_EXCL_PURPLE`, `_REGION_GREY`)
  lifted to module scope, where they now resolve as module globals (verified with symtable). AST-proved
  body-identical once the docstring reflow is normalized. This unblocks `_on_segment_nuclei`, the last node
  of that cluster. Display only: the static tour renders all four modes with `layer_display` restored from
  the session, so the image + tree goldens cover it. `open()` 4704→4632; subscripts 437; suite 673 passed;
  golden 23 passed.

- 2026-07-10 — **Decomposition B2.21** (Phase B): converted the three DISPLAY leaves of the
  `_on_segment_nuclei` cluster — `_nucleus_cell_footprint`, `_refresh_nucleus_points`,
  `_show_nucleus_overlay`; +4 plot-item promotions (the overlay image, the outline and manual-outline
  paths, the centroid scatter). All three AST-proved body-identical. Split deliberately from
  `_on_segment_nuclei` itself (116 L), which runs aiSEGcell and is **nondeterministic** — the leaves carry
  no model inference, so they land cheaply and shrink the hard one. Promotions used AST `end_lineno` to
  insert after multi-line constructor calls. `open()` 4781→4704; subscripts 437; suite 673 passed;
  golden 23 passed (the static tour renders Targeting Setup with the session's nucleus mask, so the
  overlay these draw is covered by the image + tree goldens).

- 2026-07-10 — **Decomposition B2.20** (Phase B): converted `_on_compute_readouts` — the per-cell FL
  intensity readouts the gate thresholds on, so they decide **which cells reach the WITec point list**.
  Both widgets were already promoted; only an in-method `import fl_channels as _flc` was needed.
  **PROVED byte-identical**: worktree at the pre-change commit vs the converted tree, real app offscreen,
  real session, session readouts cleared first, real button clicked — **6,422 readouts, sha256 f3f26af7…**
  on both sides. New permanent `compute_readouts` golden pins that same hash, plus a guard-the-guard test
  (`n_readouts > 1000`) so a no-op click cannot pin an empty table. Mutation-proved: binding
  `self._chk_flatfield` to another checkbox (silently skipping flat-field) leaves the dangling-globals and
  `self._x` guards green and fails only this golden. `open()` 4842→4781; subscripts 437; suite 673 passed;
  golden 21→23 passed.

- 2026-07-10 — **Decomposition B2.19** (Phase B): converted `_update_sample_preview` (the per-cell
  sample-dot preview drawn on the Targeting Setup bright field); +1 promotion (`chk_preview_pts`),
  `pyqtgraph` imported in-method. AST-proved body-identical. Display only — it draws the dots the export
  would place, it does not compute or write them (`_cached_sample_points` and `_export_gated_targets` are
  already methods and already golden-guarded). `open()` 4901→4842; subscripts 437; suite 673 passed;
  golden 21 passed.

- 2026-07-10 — **Decomposition B2.18** (Phase B): converted the `_lod_update` zoom level-of-detail cluster
  (`_lod_update_single` + `_lod_update`); +3 promotions (`_bf_item`, `_bf_detail`, and
  `_lod_detail_region` — a mutate-in-place dict, so the identity seam holds). Pure display path, no science
  output; both methods AST-proved body-identical. **Found and closed a coverage gap:** the crop branch only
  runs when zoomed past a threshold, and every existing golden renders at the default full view, so the
  substance of the function was untested. Added a `zoom_lod` scenario that zooms the real viewport to a
  fixed 1/40th window and pins each ImageItem's z/visibility/rect/shape/pixel-sha256 (the detail crop is a
  722×675 array against the 4432×4792 overview). It walks the ViewBox rather than reading
  `self._bf_detail`, so it tests the BINDING too — mutation-proved: `self._bf_detail = _bf_item` leaves the
  dangling-globals and `self._x` guards green and fails only this golden. `open()` 5019→**4901** (below
  5,000; 7279→4901 since the audit); subscripts 437; suite 673 passed; golden 19→21 passed.

- 2026-07-10 — **Dual-review follow-up: the `save_session` golden had an equal-value blind spot.** Persona
  B (data scientist) found that the fingerprint pins VALUES, not BINDINGS — and in the real session
  `acq_accumulations` and `points_per_cell` are BOTH 5, so `self._accum_spin = pts_per_cell_spin` would pass
  it and silently write a wrong accumulation count into every saved session. (My own B2.17 mutation test had
  accidentally picked a differently-valued widget and missed it.) Fixed with a phase-2 **widget-binding
  probe**: give every acquisition widget a distinct value, save again, pin what the manifest reports — an
  alias loses a value to last-write-wins, a read-site swap reports its neighbour's number. Plus a
  guard-the-guard test that fails if two probe values ever collide. **Mutation-proved both halves:** with the
  equal-value cross-binding applied, the phase-1 fingerprint golden PASSES and the phase-2 probe FAILS.
  Also corrected the notebook's PCA claim — `cluster_kmeans3` is an *exported* per-cell label derived from
  the nondeterministic PCA coords — and sharpened the P3 item with the verified root cause: `PCA()` has no
  `random_state` (`results_snapshot.py:57`, `napari_explorer.py:1011`) and sklearn selects the randomized
  solver at these dimensions. No production code changed (`targeting_window.py` byte-identical to B2.17).
  Suite 673 passed; golden 17→19 passed.

- 2026-07-10 — **Decomposition B2.17** (Phase B): converted `_save_session` (274 L, the largest remaining
  closure and the one that assembles the session **manifest** — pixel size, laser power, integration time,
  accumulations, objective, points/cell, blanks, focal tile). +11 promotions; `_SESSION_SCHEMA_VERSION`
  lifted to module scope. **Proved output-identical**, not just body-identical: a driver boots the real app
  offscreen, loads the real session, answers the file dialog, drives the real Save entry point and captures
  the `data` dict handed to `session_io.write_session_zip`; run against a `git worktree` at the pre-change
  commit and against the converted tree. **Surprise:** the fingerprints differed — so I ran the *unchanged*
  tree twice as a control and got the SAME differing fields. Nothing attributable to the refactor; the
  difference is `pca`/`pca_var` only, ≤6.2e-15 absolute (threaded/randomized SVD). `cluster_kmeans3`,
  `band_a`, `band_b`, `area`, `ids` are bit-identical. New permanent `save_session` golden scenario
  (blessed, re-run twice unblessed to confirm it guards and does not flake). **Mutation-tested:** binding
  `self._accum_spin` to the wrong widget passes the dangling-globals AND `self._x` guards — the attribute
  exists, it is merely wrong — and fails only the new golden. `open()` 5283→5019 (7279→5019 since audit);
  subscripts 437; suite 673 passed; golden 16→17 passed.

- 2026-07-10 — **Decomposition B2.16** (Phase B): converted the three leaf closures of the `_save_session`
  cluster — `_sessions_dir`, `_write_session_zip`, `_show_loading`. Every widget they read was already an
  instance attribute, so this was a pure name-rewrite + two in-method imports. One substantive edit: moved
  `from qtpy.QtCore import Qt` INSIDE `_show_loading`'s `try`, since the converter puts injected imports
  after the docstring and an import failure must not escape a best-effort progress indicator. All three
  **AST-proved body-identical** against the pre-conversion file (self._x mapped back to bare names, injected
  imports dropped, `self` removed, `ast.dump` compared; only docstring reflow differed). The new `self._x`
  guard got its first real exercise and passed. `open()` 5335→5283; subscripts 437 (unchanged); suite 673
  passed; golden 16 passed. `_save_session` itself (274 L, 29 promotions, assembles the manifest) is next and
  needs a before/after byte-identity proof of a written session zip.

- 2026-07-10 — **P0 (partial): the embedding cache could serve a UMAP computed from DIFFERENT spectra.**
  `data_fingerprint` was `md5(shape + spec.tobytes()[:512])` — 128 float32 values, i.e. the leading
  wavenumbers of cell 0 and nothing else, **0.0015% of a real 33.8 MB session**. Any change confined to
  later cells (re-merging a banded acquisition with band 1 unchanged) left shape and leading bytes
  identical → same key → the Results tab returned another matrix's coordinates. The shared project-wide
  cache file let that cross sessions; the same value is the precompute's staleness token, so a new dataset
  could also be mistaken for the in-flight one. **Demonstrated, not inferred:** two matrices differing in
  every cell but the first produced byte-identical keys. Fixed: full-array SHA-256 (dtype + shape + every
  byte, zero-copy `memoryview`) behind a `v2-` scheme tag; superseded entries are unmatchable and evicted
  on save. The "hashing the whole matrix is slow" premise was false — **measured 7.7 ms** on 33.8 MB vs the
  5–30 s UMAP fit the cache avoids. Existing on-disk caches invalidate by design (one recompute; wrong
  coordinates are not detectable, cached ones are recomputable). Mutation-tested: restoring the v1 hashing
  body reddens exactly the one regression test and leaves the other 13 green. The old fixture (3×4 = 96 B)
  sat entirely inside the 512-byte window and could never have caught this. Suite 666→673 passed; golden
  16 passed. **Residual (hygiene, not correctness):** the cache file is still project-wide — see the P0 item.

- 2026-07-10 — **Guard: `src/test_self_attrs_exist.py` (dual-review follow-up, closes the last B2 hole).**
  A closure→method conversion has two halves; the symtable dangling-globals guard only covers one. Miss a
  *call-site rewire* and you get an unresolved global (`NameError`) → caught. Miss a *widget promotion*
  (`self._x = x`) and you get `self._x` with no assignment anywhere: an `AttributeError` raised only when a
  user clicks that widget. Now cross-checked statically for every class in `src/`: attributes READ off
  `self` vs attributes DEFINED (methods, class-level, and stores anywhere in the class, incl. inside the
  giant `open()` builder). Nested `ClassDef`s are excluded (`_ScaleBarROI` has its own `self` — a real
  false positive during the manual B2 audit); nested *functions* are not, since that is where converted
  closures reach for promoted widgets. Classes WITH bases are checked for `_`-prefixed attrs only (a
  subclass may inherit `self.setAcceptDrops` from `QWidget`); base-less classes are checked for all.
  **Mutation-tested:** deleting the real `self._band_list = band_list` promotion leaves **all 654 existing
  tests green** and turns only this guard red. Codebase is clean today (0 private-missing). Suite
  654→666 passed; golden 16 passed. No production code changed.

- 2026-07-10 — **Bugfix: the session temp-file leak (found by a red gate, fixed at the cause).** A golden
  run failed with `ENOSPC`; the drive was full from **476 orphaned `tmp*.tif` = 337 GB** written by
  `session_io.read_session()`, whose five `NamedTemporaryFile(delete=False)` extracts were never removed
  (a census found leaked `.png`/`.csv`/`.npz` from every site too). The naive unlink-at-end-of-load is
  **wrong**: `write_session_zip()` re-reads `bf_path` to re-embed the original bytes, since the in-memory
  BF is a float32 grayscale collapse — so a loaded session could no longer be saved. Verified by applying
  the naive fix: **all 18 pre-existing session tests passed**. Replaced with a managed lifetime — a
  per-load dir under a dedicated scratch root, dropped by `commit_session_scratch()` from the *apply* half
  (so a failed load never deletes the live session), at `atexit`, and by a dead-owner sweep that reclaims
  crash leftovers. `_pid_alive()` errs toward "alive" so a wrong guess can never delete a running
  instance's session. New `src/raman/session/test_session_scratch.py` (16 tests) pins both directions; the round-trip
  guard was mutation-tested against the naive fix. Suite 638→654 passed; golden 16 passed. `open()`
  5330→5335 (+5: the commit call + note — a necessary bugfix, same class as the capture-guard +6).

- 2026-07-10 — **Decomposition B2.15** (Phase B, `targeting_window.open()`): converted the
  `_refresh_band_list` cluster — 5 closures (`_update_band_sel_edge`, `_refresh_band_overlay`,
  `_refresh_band_list`, `_export_band_from_button`, `_refresh_band_list_soon`) + 4 widget promotions.
  **Contained a closure CYCLE** (`soon → list → export_btn → soon`) that leaf-first cannot do; broken by a
  forward `self._refresh_band_list` rewrite (attributes resolve at call time). `open()` 5472→5330; ceiling
  ratcheted (value+comment); subscripts 437. Ran the explicit `self._x` existence audit the dangling guard
  can't do (43 methods / 39 attrs / 80 refs, **0 missing**). Golden + suite green; `compute_bands` renders
  the band list + overlay, so these paths are exercised on the real session.
- 2026-07-10 — **Decomposition B2.14** (Phase B, `targeting_window.open()`): converted `_open_gate_dialog`
  (90L, single closure) — the FL gate-config modal dialog (histogram + draggable threshold → `fl.gates`).
  Qt/fl_channels/numpy/pyqtgraph import in-method; `central`→`self._central` (already promoted). `open()`
  5563→5472; ceiling ratcheted (value+comment); subscripts 437. Body-identical; gate config only records
  user choice (no science computed). Dangling guard clean; golden + suite green.

- 2026-07-10 — **Dual-review follow-up: hardened the acquisition fingerprints (findings #2 + #3 → all 4
  resolved).** `_export_fingerprint` now emits BOTH a sorted-rows SHA and an order-sensitive SHA (a WITec
  list's row order = stage-visit sequence + blank interleave; previously a reorder was invisible).
  `_band_plan_fingerprint` now HASHES the per-cell dicts (`band_cells`/`cell_band`/`cell_ids`/`cell_group`/
  `band_blanks`) instead of inlining ~5k cell ids — `band_compute_fingerprint.json` was ~600 KB/16k lines
  and wouldn't scale to 52k–527k cells; kept scalars + per-band counts + a sample readable. Re-blessed the
  compute_bands/export_gated/run_pipeline goldens (format-only; app output unchanged, equivalence already
  proven). Golden + suite green.
- 2026-07-10 — **Dual-review follow-up: guarded `_export_one_band`.** STEP-6 review of B2.7–B2.13 (senior
  dev + data scientist, both confirming body-identity; synthesis in SESSION_LOG) found the per-band WITec
  export had no forward golden. Added an `export_bands` scenario (Compute Bands → export every band → pin
  per-file point count + BOTH sorted & order-sensitive SHA — the order hash also closes review finding #2's
  order-insensitivity for this path). Fixed a stale `_update_dot_sizes` comment (finding #4). Test-only; no
  open()/subscript change. Golden + suite green. *Remaining review items: #2 add order hash to the existing
  export_gated/run_pipeline fingerprints; #3 hash the per-cell dicts in band_compute_fingerprint.json so it
  scales.*
- 2026-07-10 — **B2.13: resolved the `_overlay_pointlist_from_path` dead-code question + fixed a stale CI
  ceiling.** Investigation (git history + reading `_restore_point_list`) showed the overlay-on-session-load
  was INTENTIONALLY removed (`# path only; no stale overlay — gate workflow draws its own`), so the helper
  is genuinely dead — **deleted** it (78 lines) + the stale NOTE. *Honest guard fix:* found `MAX_FN_LINES`
  had been left at **6946** since B2.4 (only the history comment was ratcheted, not the value) — test stayed
  green but the guard was loose; corrected to the true **5563**, and `MAX_SUBSCRIPTS` 441→**437**. Net Phase
  B: open() 7279→5563 (23.6% below audit). Dangling guard clean; tightened metrics pass; golden + suite green.
- 2026-07-09 — **Decomposition B2.12** (Phase B, `targeting_window.open()`): converted
  `_overlay_pointlist_from_path` (75L, projects a saved point_list.csv onto the BF overlay) to a method.
  **Finding: it is uncalled/dead** — no reference anywhere in src/ despite a NOTE claiming session-load uses
  it (stale). Corrected the NOTE + spawned an investigation task (restore-a-silent-overlay-regression vs
  delete-dead-code). `open()` 5639→5566; ceiling ratcheted; subscripts 441. Dangling guard clean; golden +
  suite green.
- 2026-07-09 — **Decomposition B2.11** (Phase B, `targeting_window.open()`): converted the
  `_on_segment_mosaic` "Segment cells" cluster — 3 closures (`_refresh_readouts_indicator`/
  `_show_mosaic_cells`/`_on_segment_mosaic` 212L) + 12 widget/plot-item promotions (the 7 `_mosaic_*_item`
  overlay layers + `_sample_pts_item`/`central`/`seg_mosaic_diam`/`lbl_seg_count`/`lbl_readouts`). `open()`
  5915→5639; ceiling ratcheted; subscripts 441. Segmentation-producing path: verified by body-identity +
  dangling guard + golden (renders the loaded mosaic via `_show_mosaic_cells`) + suite. *No before/after
  here on purpose — re-running Cellpose isn't bit-deterministic, so a fresh-segmentation diff is
  meaningless; the refactor doesn't touch the Cellpose call, and the overlay render is golden-pinned.*
- 2026-07-09 — **Decomposition B2.10** (Phase B, `targeting_window.open()`): converted `_export_one_band`
  (75L, the per-band WITec export helper) — standalone, no new promotions (both widgets already promoted in
  B2.8). `open()` 5991→5915; ceiling ratcheted; subscripts 441. Body-identical rebind over already-guarded
  export machinery (write_point_list_csv / apply_similarity / _sample_points_for_cell / _live_band_blanks),
  so verified by dangling guard + golden + suite (no separate before/after — proportionate for a small
  mechanical helper sharing the B2.8/B2.9-proven paths). Dangling guard clean; golden + suite green.
- 2026-07-09 — **Decomposition B2.9** (Phase B, `targeting_window.open()`): converted the `_on_run` "Run
  pipeline" cluster — 4 closures leaf-first (`_default_cell_diam_px`/`_run_cellpose_setup`/
  `_update_dot_sizes`/`_on_run` 368L) + 5 widget promotions (`plot`/`_cells_item`/`_blanks_item`/
  `pxsz_spin`/`blank_spin`) + 2 dot-constants lifted to module scope. **`open()` 6388→5991 — first time
  under 6,000** (1,288 / 17.7% below the 7,279 audit baseline). Acquisition-critical (whole-population WITec
  export): **proved output-identical** (pre-B2.9 worktree vs HEAD — same 5,324-point list, same SHA-256) +
  added a permanent `run_pipeline` golden. Dangling guard clean; ceiling ratcheted; subscripts 441; golden +
  suite green.
- 2026-07-09 — **Decomposition B2.8** (Phase B, `targeting_window.open()`): converted `_export_gated_targets`
  — the WITec point-list **export** path — to a method (standalone: its deps were converted in B2.7),
  + 3 widget promotions (`pts_per_cell_spin`/`focal_tile_spin`/`out_csv_edit`). Picked by the now-robust
  `depgraph.py` (highest line-yield ÷ cost). Converter hardened to rewire *bare* references (the ops-dict
  `targeting_shared['export_targets'] = _export_gated_targets`), not just calls. `open()` 6584→6388; ceiling
  ratcheted; subscripts 441. **Proved output-identical** (pre-B2.8 worktree vs HEAD: same summary, same
  23,467-point CSV, same SHA-256) + added a permanent `export_gated` golden. Dangling guard clean; golden +
  suite green.
- 2026-07-09 — **Acquisition-path behavioral guard added** (closes the B2.7 verification boundary): a
  `compute_bands` GUI interaction scenario (`gui_capture.py`) drives the real "Compute Bands" click on
  `Save_Session_21` and a new golden (`band_compute_fingerprint.json`) pins the numeric band-plan output
  (n_bands, per-band cell ids, cell→band, transform, blank binning) — so a silent change to
  `_compute_band_plan` / `_gated_cells_for_banding` now FAILS a test even though panels still render. Proved
  B2.7 output-identical by running the same driver on a pre-B2.7 worktree (closures) vs HEAD (methods):
  byte-identical fingerprints (20 bands, 5277 cells). First interaction scenario pinning *downstream
  values* (partial progress on the P0 "2–3 interaction scenarios" item; synthetic-session-into-CI still
  open).
- 2026-07-09 — **Decomposition B2.7** (Phase B, `targeting_window.open()`): converted the `_compute_band_plan`
  cluster — **8 closures** (`_corner_pts`/`_corner_count`/`_read_stage_pairs`/`_focus_surface_or_none`/
  `_fl_cid_to_name`/`_fl_label_to_name`/`_gated_cells_for_banding`/`_compute_band_plan`) — leaf-first, plus
  1 widget promotion (`band_tol_spin`→`self._band_tol_spin`). Modules imported in-method (no hoist → keeps
  lazy-import startup). **`open()` 6827→6584 (−243, the largest single step).** Driven by a tokenize/ast
  converter (comment/string-safe rewrites; leaf-first cascades the call rewiring). Dangling guard clean;
  golden 10/10; suite 638; subscripts 441. *Boundary: golden confirms build+load, not the Compute-Bands/
  export clicks — correctness rests on verified body-identity + the tested pure science modules.* Method:
  dependency-graph analysis picks the highest-yield reachable cluster (see the B2.5+ plan note).
- 2026-07-09 — **Decomposition B2.6** (Phase B, `targeting_window.open()`): converted the 2 closures the
  `_log` promotion unblocked — `_live_band_blanks` (re-bins placed blanks into the band plan for export)
  and `_ensure_band_fill` (band-fill overlay cache) — now that their free vars are ⊆ `{_state, self}`.
  Done via a script (delete-by-signature+indent-span, assert-1 call-site rewire) so no 66-line body was
  hand-retyped. `open()` 6940→6828; ceiling ratcheted; subscripts 441. Dangling guard clean; golden 10/10;
  suite 638. `{_state,self}` tier now empty — next needs promoting more shared locals (`_np`, `plot`, …).
- 2026-07-09 — **Decomposition B2.5** (Phase B, `targeting_window.open()`): promoted the GUI status-line
  writer `_log` (the most-shared local — read by 63 closures, 188 calls) to a `TargetingWindow` method +
  `status_box`→`self._status_box`. The 188 call sites were rewired via a `tokenize`-driven pass (only exact
  `_log` NAME tokens in call position — safe against `_ensure_exclusion_log(`/comments a blind replace
  would corrupt). `open()` 6946→6940; ceiling ratcheted; subscripts 441. Dangling guard clean (would fail
  on any missed call site → completeness machine-checked); golden 10/10 (load's `_restore_scan` calls
  `self._log` ~10× → behaviorally exercised on the real session); suite 638. **Honest payoff:** unblocked
  only 2 further closures immediately (`_live_band_blanks`, `_ensure_band_fill`) — the tier is genuinely
  entangled; several more shared locals (`_np`, `plot`, `_show_loading`, …) must be promoted before a wave
  converts. `_log` is the largest single one.
- 2026-07-09 — **Decomposition B2.4** (Phase B, `targeting_window.open()`): converted the last 4 thin
  1-line `_state`-only delegators (`_cached_sample_points`, `_next_landmark_to_place`, `_point_on_cell`,
  `_pick_cell`; each forwards to a module-global pure helper) to methods. **The entire `_state`-only
  closure tier is now methods.** `open()` 6968→6946; CI ceiling ratcheted to 6946; subscripts 441.
  Dangling guard clean; golden 10/10; suite 638. Next tier = closures reading >1 `open()` local, which
  need those shared locals promoted to instance attributes first (the harder scope→self surgery).
- 2026-07-09 — **Decomposition B2.3** (Phase B, `targeting_window.open()`): converted the 8 remaining
  *substantive* `_state`-only closures to `TargetingWindow` methods (`_confirm_band_recompute`,
  `_acq_cells_and_bands`, `_fl_name_for_index`, `_ensure_band_field`, `_hide_loading`,
  `_recompute_spatial_gates`, `_ensure_blank_labels`, `_build_blank_targets`), rewiring all call sites
  (incl. `_hide_loading`×9, `_recompute_spatial_gates`×8) to `self.…`. `open()` 7140→6968; CI ceiling
  ratcheted to 6968; subscripts unchanged (441). Dangling guard clean; golden 10/10; suite 638 passed.
  Only the 4 thin 1-line delegators (`_cached_sample_points`, `_next_landmark_to_place`, `_point_on_cell`,
  `_pick_cell`) remain in the `_state`-only tier — low value, deferred.
- 2026-07-09 — **Decomposition B2.2** (Phase B, `targeting_window.open()`): added the `self._state`
  identity seam and converted 3 `symtable`-proven `_state`-only closures to `TargetingWindow` methods
  (`_invalidate_sample_pts_cache`, `_band_index_at_pixel`, `_acquired_points_disp`). `open()` 7197→7140;
  CI ceiling ratcheted to 7140; subscript count unchanged (441). Dangling-globals guard clean; golden
  10/10; suite 638 passed. 12 `_state`-only closures remain.
- 2026-07-09 — **P0-2 (loud failure): done.** Every silent `except: pass` in the app path is now loud
  (~97 sites across session_io / targeting_window / napari_explorer / explore_window), graded by a
  parallel classification pass into 8 `warning` (data/science) + the rest `debug` (cosmetic). Risk #2
  closed. Residual: informational `print()`s (low value). `app_logging` went 1→4 adopters.
- 2026-07-09 — **P0-3 (extract inline science): done.** Cell-selection science (polygon lasso +
  FL-threshold) extracted to a pure, tested `gating.py`; the other targets were already pure
  (clustering/PCA builders; `analysis_ingest` exclusion). Residual band-export selection tracked under B1.
- 2026-07-09 — **CI regression metrics live** (`src/test_codebase_metrics.py`, the "two numbers"
  guardrail): longest-function length + `art[`/`_state[` subscript count both fail-if-rise. Ratcheted with
  every decomposition increment (7279→7197 so far).
- 2026-07-09 — **Decomposition beachhead started** (Phase B, `targeting_window.open()`): B2.0 lifted 7
  self-contained leaf helpers to module scope; B2.1 delegated the pure click→cell/landmark geometry to
  `targeting_geometry.py`. `open()` 7279→7197. Method: `symtable` free-var ranking to pick provably-safe
  extractions. See `docs/superpowers/plans/2026-07-09-per-cell-data-model-plan.md`.
- 2026-07-09 — **P0-1 (integrity net): partially done.** `RamanDataset.validate_or_raise()` is enforced at
  the `analysis_ingest` choke-point (every built/loaded analysis `art` is checked; golden-verified on the
  real session). **Residual:** FL re-keying by cell id (positional→id-keyed) — wide blast radius, deferred.
- 2026-07-09 — Document created from the 6-lens codebase-health audit. Nothing ticked yet; P0 is the
  recommended next work.
