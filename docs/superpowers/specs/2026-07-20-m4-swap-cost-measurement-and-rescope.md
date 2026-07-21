# M4 re-scope — the measured cost of "Open well", and why the persistence layer is deferred

**Status:** Measurement + decision. Supersedes the M4 scope in
`2026-07-20-canonical-staleness-signature-design.md` §Scope ("Out (next steps)") and the "12.6 s"
figure quoted in the Phase-1 planning docs and `RESEARCH_NOTEBOOK.md`.
**Date:** 2026-07-20 (late evening). On `main` (Phase-0/1/2 + the staleness signature all merged, `eb40b80`).

## 1. The headline: the quoted baseline measured half the work

Every M4 planning doc justifies persistent caching with "swap-in ≈ 12.6 s (re-load + re-preprocess)".
**That number contains zero rebuild time.** `scripts/bench_swap.py` performs a *self*-swap (reloads the
same bundle), and `_maybe_autobuild` is gated on `recipe.signature() != art["built_from"]`
(`explore_window.py:1846-1848`). Reloading identical content reproduces an identical signature, so the
"forced sync rebuild" short-circuits. The benchmark measured the session **load** only.

Measured on the real 1.5 GB session (`Save_Session_21_Date_7_7_26.zip`), instrumenting the two
statements of `WellSwapDriver._materialize_destination` separately, n=2 per arm:

| Arm | Load (`_load_session_path`) | Rebuild (`_maybe_autobuild(sync=True)`) | Total swap-in |
|---|---|---|---|
| **SELF** (signature unchanged — what the docs quote) | 13,070 ms | **11 ms** (no-op) | 13,081 ms |
| **CROSS-WELL** (signature moved — the real cost) | 13,168 ms | **23,091 ms** | **36,258 ms** |

Reference points from the same run: cold session load 21,880 ms; cold build 19,717 ms.

**A real well→well "Open well" costs ~36 s, ~3x the documented 12.6 s.** The cross-well arm was
produced by invalidating `_art["built_from"]` immediately before the swap, which is exactly the
condition a different well's data creates; the rebuild it triggers is a genuine
`build_art_from_merged` over the well's real spectra.

### 1b. Both halves are large — neither "cache the art" nor "target the load" was right

The original scope (cache the built art) assumed the build dominated; the first read of the SELF
measurement suggested the load dominated. **Both are wrong in isolation:** load ≈ 13 s and build ≈ 23 s.
A perfect built-art cache removes only the build (→ ~13 s, a 2.75x win) and *structurally cannot*
remove the load, because the cache key is derived from the loaded state (`recipe_from_explore_state`
reads `band_results`, `labels`, `mosaic_cells`, `um_per_px`). ~13 s is still not "instant".

## 2. Decision: take the free wins first; defer the persistence layer

**The persistence layer is DEFERRED, not cancelled.** Rationale:

1. **The build is inflated by a fixable defect, so caching would be benchmarked against a wrong
   baseline.** On a cross-well swap two full `build_art_from_merged` passes run *concurrently*: the
   mid-load async autobuild (`targeting_session.py:666`) and the forced sync rebuild, which runs
   `_apply(_compute())` inline and therefore never supersedes the same-group task; `Task.cancel()` is
   cooperative-only and `_compute` never checks it (`qt_worker.py:85-94`). The in-swap build (23.1 s)
   exceeding the uncontended cold build (19.7 s) by ~3.4 s is consistent with this contention.
2. **The build cost is largely a known, unfixed inefficiency.** `RamanPreprocessor.transform`
   constructs a fresh `pybaselines.Baseline` fitter *inside* the call and loops per spectrum
   (`preprocess.py:219-224`), and `analysis_ingest.py:178-191` calls it once **per cell** (~2,045
   separate calls covering ~7,300 arPLS solves). Batching these is already on the roadmap
   (`docs/CODEBASE_HEALTH.md:271-274`). Caching an avoidably-slow computation is the wrong order.
3. **Caching opens a large correctness surface over the choke-point that protects the science** — see
   §4. Opening it to buy a speedup that cheaper, risk-free fixes may largely deliver is a bad trade.
4. **The async-load machinery already exists and was deliberately bypassed.** `_load_session`
   (`targeting_session.py:1229-1235`) already runs the Qt-free `_read_session` on a worker with a
   determinate progress bar; the swap calls the synchronous `_load_session_path` instead. Making the
   swap async is the only intervention that pays off **regardless of which half dominates**.

**Order of work:** (A) correct the record → (B) fix the correctness bugs below (they are real *today*,
independent of caching) → (C) take the free performance wins → (D) **re-measure** → (E) make the swap
async so it *feels* instant → (F) only then re-evaluate the persistence layer against the new numbers.

## 3. Pre-existing correctness bugs found (independent of M4 — worth fixing regardless)

These were surfaced while reconning the cache and are **not** caused by it. Each is a real defect in
shipped code.

- **B1 — stale-mask carryover (blocker).** `_restore_labels` assigns only when the bundle carries the
  data: `if bundle.get("labels") is not None: self._state["labels"] = bundle["labels"]`
  (`targeting_session.py:821-822`); `_restore_cells` has the same shape (`:674-675`). `session_io`
  leaves both `None` on absence **and on a swallowed decode exception**. So a session whose
  `labels.npz` is missing or fails to decode silently **inherits the previously-loaded session's
  segmentation mask**, and the build then derives `present`/centroids/areas from the wrong mask while
  using the new session's spectra. Note `nucleus_manual_mask` on the very next line (`:826`) assigns
  *unconditionally* — the correct pattern is already in use one line below, which indicates oversight.
- **B2 — `background_spectrum` never reset on load (blocker for the co-primary RAW arm).** Exactly one
  writer in the codebase (`explore_window.py:1595`, inside the band-build `_apply`) and four readers
  (`ask_panel.py:238,411`, `group_stats_panel.py:195`, `band_assignments_panel.py:304`) that use it as
  the RAW-arm subtrahend. It is a runtime-only field (`app_state.py:166,177`) that **no load path
  resets**. Any path that reaches analysis without a successful band-build `_apply` — a cells-only
  destination, a cancelled build, an early-returning build — leaves the *previous* session's mean-blank
  resident to be subtracted from the *new* session's raw spectra. Under caching it becomes unconditional.
- **B3 — `built_from` is stamped before validation.** On both build paths `built_from` is set
  (`explore_window.py:1365`, `:1592`) *before* `validate_or_raise`, and the `DataModelError` branch
  returns early. A validation-failed, half-applied art therefore carries a signature that matches, so
  the autobuild gate will never rebuild it. `built_from` is consequently **not** safe as a
  cache-write trigger or a post-condition.
- **B4 — embedding cache clobbered on load.** `read_session` unconditionally overwrites the
  destination's on-disk embedding cache with the copy bundled in its zip (`session_io.py:763-772`), a
  plain binary write rather than a merge — discarding every embedding computed since that well was
  last saved.
- **B5 — `embed-precompute` is not actually cancelled by the swap quiesce.** `Task.cancel()` sets a
  cooperative flag the worker never reads, so well-A's UMAP/t-SNE can complete *after* the swap and
  write its coordinates into **well-B's** cache file — cross-well contamination.
- **B6 — the art's key set is not constant.** `build_art_from_merged`'s empty-ids branch omits
  `n_gate_out_of_round` (`analysis_ingest.py:135-144` vs `:211-220`), so a well where zero measured
  cells match the segmentation yields an 18-key art. Any fixed-schema cache writer would `KeyError`.
- **B7 — the SAME carryover bug on the nucleus mask (found while fixing B1; NOT yet fixed).**
  `_restore_labels` (~`:845`) still has `if bundle.get("nucleus_mask") is not None:`, and
  `_restore_gates_and_overlays` has the same shape for `nucleus_cell_status`. Neither has any other
  load-path reset (`_apply_bf_loaded` does not clear them), so **session B inherits session A's nucleus
  mask** — which feeds the **Nuclear-vs-Cytoplasm paired Raman test in the Ask tab**, i.e. a scientific
  result, not just a display. This is deliberately NOT a one-line fix like B1: `_show_nucleus_overlay(None)`
  raises (`np.asarray(None, dtype=bool)`), so the overlay-clearing path has to be written and tested.
  **Tracked as its own task.**

### Data-integrity implication of B1/B2/B7 (for the operator)

These are *within-run* carryovers: they require opening a **second or later** session inside one app
run. A figure produced from the **first** session opened in a run is unaffected, and **nothing written
to disk was ever wrong** — the bug is in what the in-memory state carries forward, not in any saved
bundle. Re-opening a session in a fresh app run reproduces the correct result.

## 4. If/when the persistence layer is built, these guards are mandatory

Recorded now so the analysis is not repeated. From the two adversarial reviews:

- **G1 — version-stamp the key.** `signature()` has **no** version term, so a cache written by an older
  build is served verbatim by a newer one with different semantics. Add a `BUILD_SEMANTICS_VERSION`
  folded into the payload, backed by a CI test pinning an AST hash of `build_art_from_merged` +
  `RamanPreprocessor.transform/fit_transform` so editing them fails until the version is bumped.
- **G2 — re-derive the side-effects on every materialize.** `st['background_spectrum']`, the FL
  cid→name join, and `_art_raw` are produced *outside* `build_art_from_merged` and are not
  reconstructible from its output. Cache the **pre-round-view** builder output and re-apply
  `apply_round_view` + the FL join on reload, which removes `round_view` and display names from the
  correctness surface entirely.
- **G3 — run the two refuse-guards on the reload path**: the committed/frozen-labels refusal
  (`analysis_ingest.py:108-112`) and `validate_or_raise` (`:227-228`). A reload that skips them turns
  two hard refusals into no-ops.
- **G4** — close B1 before persisting anything, or a well-A/well-B hybrid becomes a *permanent* key.
- **G6** — do not use `built_from` as the write trigger (B3); assert an explicit post-condition
  checklist instead.
- **G7 — integrity + fail-open**: signature match AND schema-version match AND sha256 over the member
  bytes; any failure (absent, mismatch, decode error, `ImportError`) falls through to a real build,
  logged at warning, never raised.
- **G8 — a checked mode, mutation-verified**: reload-and-recompute, assert bit-equality, and prove the
  guard goes RED.
- **Do not route it through `session_zarr` as it stands** — it drops 10 of 23 keys *by design*,
  including `spectra_raw`/`point_spectra_raw`/`wn_raw` (Herb's hard RAW requirement) and the
  `experiment_id`/`well_id`/`batch_id` identity spine; and `zarr` is an optional extra.
- **Do not add a per-`well_id` embedding key** — the cache is already content-addressed (a full-matrix
  sha256) and its filename is already keyed by the loaded session path, so wells are already separated.
  B4/B5 are the real defects there.

## 5. Method note

Measured with a subclass of the **production** `WellSwapDriver` overriding only
`_materialize_destination`, so the numbers come from the real path rather than a reimplementation.
Native Qt platform with `_CAPTURE_READY` set (window painted invisibly) — `QT_QPA_PLATFORM=offscreen`
cannot be used, as napari's vispy canvas dies with `GLError 1282` before any timing runs.
`scripts/bench_swap.py` defaulted to offscreen and so crashed on its own documented invocation; fixed
in this change.
