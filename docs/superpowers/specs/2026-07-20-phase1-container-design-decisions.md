# Phase 1 — Experiment container: architecture decisions (pre-plan)

**Status:** Design decisions (recon-grounded, pre-plan). Feeds the bite-sized Phase-1 plan.
**Date:** 2026-07-20. **Depends on:** Phase-0 foundations (merged to `main` @ `c4e781e`).

Grounded in a read-only recon of the container integration surface (AppState, session load/save, per-well
widget state, swap machinery, AcquisitionSession). File:line anchors are to `main` at merge.

---

## The central decision (dissolves the A0 "24 AppStates won't fit" blocker)

**The active-well swap reuses the EXISTING single-session load path — it mutates the ONE shared `AppState`
in place, rather than holding N live `AppState`s.**

Why this is correct and low-risk, from the recon:
- The app is already architected around **exactly one open session per process**, held in one shared
  `AppState` published **by identity** through `_targeting_shared["state"]` (`targeting_window.py:199`) and
  cached as `self._state`/`self._art` in every window (`targeting_window.py:205`, `explore_window.py:2223`).
- Loading a new session already **repopulates that same `AppState` instance** ("reused across every session
  open", `targeting_session.py:497-499`) by running an order-pinned `_restore_*` pipeline
  (`targeting_session.py:1151-1163`).
- Therefore **"activate well B" ≡ "load B's bundle into the existing AppState/windows"** — the exact
  operation the app performs today, which already works on Herb's ~1.6 GB session. Only **one well is ever
  resident**, so the tens-of-GB blowup (program-plan A0) cannot occur *by construction*, not by a RAM budget.
- A naive "re-point the bridge at a second AppState" is the trap: every window holds the old object by
  identity → stale references. Mutate-in-place avoids it and matches existing contracts.

**Consequence:** the A0 memory benchmark changes role — from a *go/no-go blocker* to a *swap-timing
acceptance test* (below). The footprint of one resident well is whatever a single session already costs today
(dominated by `bf_img` ~700 MB + full-res `labels`/`nucleus_mask`/FL `stack`, `app_state.py:220-236`).

---

## Decisions

1. **Container shape.** A new `session/experiment.py` with:
   - `Experiment` — holds a stable `experiment_id` (UUID), plate metadata, and an ordered dict of
     **`WellHandle`s** (lightweight: `well_id`, status, on-disk bundle ref, a small cached per-cell obs
     table — NO `bf_img`/labels/FL arrays), plus which well is `active`.
   - `activate(well_id)` = persist the current active well's state (see #4), then load `well_id`'s bundle
     into the shared `AppState` via the existing load path; set it active.
   - Only the active well is materialized; handles are cheap so 24 fit trivially.

2. **Persistence = plate-over-zip FIRST (defer zarr).** Each well is stored as **today's `.zip` session
   bundle** (reuse `write_session_zip`/`_read_session_impl` verbatim). The `Experiment` is a **small index
   file** (JSON sidecar to start) referencing well bundles by relative path + `well_id`, carrying plate
   metadata, well-groups, timeline, and the `experiment_id`. Bump the `.zip` manifest schema
   (`_KNOWN_SCHEMA_VERSION=3`, `session_io.py:30`) so each well bundle persists its
   `experiment_id`/`well_id`/`batch_id` (today these art keys are dropped on save — `session_zarr.py:73-77`,
   absent from the `.zip` path). `session_zarr.py` stays dormant/unwired; wiring it is a later swap-in
   (program-plan A11: plate-over-zip first, fold zarr in as the per-well store later).

3. **1-well import (low-risk first milestone).** A legacy single session already IS a complete well. Import =
   assign it an `experiment_id`/`well_id`, register it as the sole `WellHandle` of a 1-well `Experiment`, and
   point the active handle at today's exact load path (`_load_session_path`, `targeting_session.py:1250`). Its
   possibly-empty `acquisition_sessions` list is the legacy case already handled everywhere via `None`/`[]`.

4. **Swap-state (A5/A6) — correctness first, warm-swap optimization second.** Because a swap reuses the
   full save→load, the ~27–35 targeting widget values (`targeting_session.py:169-236`) and Explore instance
   attrs (`_groups`/`_axis_state`/`_gate`/`_view_mode`/`_heat`, `explore_window.py:2222-2247`) are captured
   **by the existing save** — no data is stranded. First cut: swap = full persist + load (correct, maybe
   slow). Optimization: a lightweight **`to_persisted()`** capturing only the small state (widgets + Explore
   attrs + AppState persisted fields) WITHOUT re-writing the unchanged mosaic, so a warm swap skips the
   ~700 MB rewrite. Introduce a minimal `PERSISTED_KEYS` contract shared by swap and save (none exists today —
   `results_window.rehydrate` is a stub, `results_window.py:415`). **Dirty-guard the swap** (confirm/auto-
   persist before swapping away), mirroring the existing re-segmentation confirm — there is no `QUndoStack`.

5. **Per-process singletons → per-well keys.** `current_session_key()`/`_current_session_path` (drives the
   Results **embedding-cache** filename, `session_io.py:71-85`), the per-well **scratch** lifetime
   (`session_io.py:173` — must not commit-drop a swapped-out well whose originals are needed for re-save),
   and the shared **exclusions log** (`session_io.py:772-774`) each assume one well. Key them per-well so a
   swap/pool doesn't collide or delete siblings' data.

6. **Do NOT confuse axes.** `AcquisitionSession`/`round_id` (`core/acquisition_session.py`) is the
   **within-well** re-acquisition/storage-time axis (rounds are re-mounts of the SAME well). The new
   **experiment ⊃ well** axis is orthogonal (an experiment contains wells; a well contains rounds). The
   Phase-0 `batch_id` stays a placeholder (Phase-1 does NOT make it the biological-prep axis — that's the
   Phase-1 *Seed event*, a later sub-step).

---

## Persistent derived-result caching — DECIDED (Herb, 2026-07-20)

**Principle:** expensive derived results that rarely change (UMAP/t-SNE **embeddings**, the **built/preprocessed
art**, and on-demand analysis outputs) should be **persisted and RELOADED on swap, not recomputed every time.**
Herb accepts **larger well bundles** for a smoother-feeling app. This makes M4 (warm-swap) a **persistent**
cache (disk-backed, travels with the well), not merely in-memory, and elevates smooth well-switching as a
product priority.

**What already caches today (extend, don't reinvent):** the Results embedding cache is disk-backed (keyed by
`current_session_key()`); `labels`, `band_results`, `group_stats_result` persist in the bundle. The built art
is currently **rebuilt** from `band_results` on every Explore entry (arPLS+L2 preprocessing over every cell) —
the prime new caching candidate (it is also the swap-in latency the review flagged, C6).

**MEASURED (2026-07-20, `scripts/bench_swap.py` on the real 1.6 GB session, native GL):** a correct M2
self-swap is **swap-out ≈ 0 ms, swap-in ≈ 12.6 s** (load + forced-sync rebuild + restore), vs the <500 ms
target. So M2 is CORRECT but far from smooth, and the cost is entirely swap-**in** (re-load + re-preprocess) —
exactly what this caching decision + M4 address. This number is the M4 baseline; the `to_persisted()`
mosaic-rewrite skip (a swap-OUT cost) would not have helped, confirming the review's C6 point. M4 must reload
the built art (and embeddings) from the signature-keyed cache to approach the target.

**The one hard safety requirement (scientific integrity):** every cached result MUST be keyed by a
**content/provenance staleness signature** of its inputs (the `built_from`-style token: `band_results`
content + preprocessing config + excluded-cell set + FL/round scope). A cached result is reloaded **only** when
its inputs are unchanged, and **recomputed** — never shown stale — when the user excludes a cell, re-segments,
or changes preprocessing. A path-keyed cache alone is unsafe (excluding a cell would not invalidate it). This
**elevates register gap-19 (unify to ONE canonical staleness signature) to a prerequisite** for the caching
work: land the signature before persisting derived results, or a reload could silently show a stale figure.

**How it fits the milestones (no change to in-flight M2 stage-1):**
- **M2:** keeps its correctness contract — the destination art is fully materialized *before* restore — but
  "materialize" becomes **rebuild-OR-reload-from-cache** behind ONE seam, so M4 can swap in the reload path
  without touching the swap logic. The M2 stage-1 primitives (cancel_build / capture-restore / state-bleed) are
  caching-independent — unaffected.
- **M3:** persist the signature-keyed cache into the well bundle (bigger bundles are acceptable per this
  decision); make the embedding cache **per-well** and content-keyed (fixes the path-only key).
- **M4:** the warm-swap reloads the cached art/embeddings when the signature matches; recompute only on a miss.

---

## Design-review corrections (2026-07-20 — SUPERSEDES the Decisions/Milestones/Risks below where they differ)

A 2-persona design review (dev-architect + data-scientist) **verified the linchpin against the real code**
(CONFIRMED: one `AppState`, published by identity, reloaded in place via the order-pinned `_restore_*`
pipeline; the identity-published `_art` is mutated in place and safe — `targeting_session.py:493-499`,
`explore_window.py:2222`, `results_window.py:92`). But it caught the corollary "reuse save/load captures ALL
per-well state" as **FALSE**, plus several corrections. All folded in here:

- **C1 (verified gap — PULL INTO M1). The Phase-0 spine columns never reach the analysis-facing `self._art`.**
  `explore_window._apply` (`:1559-1578`) syncs only 13 legacy keys into `self._art`; the spine keys
  (`batch_id`/`experiment_id`/`well_id`/`spectra_raw`/`point_spectra_raw`/`wn_raw`/`sample_meta`/`point_*`)
  land only in `self._art_raw`, which **no analysis panel reads** (get_art→`_art`; get_raw_art→`_art_raw` is
  rounds-table/banners only). Grep confirms **zero** production assignments of spine keys onto `_art`. So
  pooled analysis / the split-governor / `n_batches` would silently see `None`/`batch0`. **Fix:** extend the
  `_apply` sync to copy the (round-filtered) spine + raw keys into `self._art` **in place** — this completes
  Phase-0's intent and is a prerequisite for any spine consumer. Add as an **M1** task (small, high-value).

- **C2 (correctness, not speed — RESTRUCTURES M2/M4). Explore/Results transient state is NOT saved.**
  `_groups` (manually-named groups — a real Group-Stats input, `group_stats_panel.py:110`), `_axis_state`,
  `_gate`, `_view_mode`, `_heat`, and Results `_grp_a/_grp_b/_sel` live on the window, are **cleared on every
  art rebuild** (`explore_window.py:1600`, which a swap triggers), and are **never persisted**
  (`results_window.rehydrate` is a stub). So a naive swap silently resets named groups + view state — the
  exact silent cross-sample contamination the plate review flagged (P1#5). **Decision (made, no reset
  allowed):** the swap **captures this transient state into the in-memory `WellHandle` on swap-out and
  restores it on swap-in** — a *correctness* requirement of **M2**, not the M4 speed optimization. M3 then
  persists it to disk. (So the PERSISTED_KEYS enumeration is an M2 correctness construct, not M4-only.)

- **C3 (swap precondition — ADD TO M2). In-flight background workers must be quiesced.** The dirty-guard
  covers unsaved *edits*, not in-flight *compute*. A Group-Stats / embeddings / Ask / field-reconstruction
  run started on well A whose main-thread `on_done` fires after a swap to B applies A's provenance-stamped
  result onto B (`group_stats_panel` writes `_state['group_stats_result']`). **Fix:** the swap cancels/
  quiesces in-flight `qt_worker` tasks OR stamps each `on_done` with the active `well_id` and drops the apply
  on mismatch. State it as a swap precondition.

- **C4 (pooling identity — specify now, enforce in Phase 3). `cell_id` and `round_id` are WELL-LOCAL.**
  `ids` are per-segmentation label ids; `session0` recurs in every well; `batch:{acq_date}` collapses two
  *different* wells measured the same day. **Fix:** the pooling layer keys cells as `(well_id, cell_id)` and
  rounds as `(well_id, round_id)`; `batch_id`-from-`acq_date` is **not** a cross-well grouping until the
  Phase-1 Seed event (consistent with plate-review §3a); add a pooled-identity guard that refuses
  concatenation of unqualified ids.

- **C5 (RESTATE Decision #2). Persist only what is non-derivable.** `batch_id` and the raw arrays
  (`spectra_raw`/`point_spectra_raw`/`wn_raw`) are **re-derived at ingest** (from the already-persisted
  `acquisition_sessions` + `band_results`) — **do NOT store them** (double-sourcing risks disagreement). The
  genuinely non-derivable spine field Decision #2 omitted is **`sample_meta`** (cascade-filled metadata).
  Identity (`experiment_id`/`well_id`) is owned by the `WellHandle`/index and re-stamped at ingest, so it
  need not live in the bundle (persist for standalone-bundle robustness only). The schema bump, if done,
  touches **BOTH** `targeting_common._SESSION_SCHEMA_VERSION` (writer, `:41`→stamped `targeting_session.py:239`)
  **and** `session_io._KNOWN_SCHEMA_VERSION` (reader, `:30`) **plus a migrate-on-read branch**. The earlier
  `session_zarr.py:73-77` citation was mis-applied (that is the dormant zero-caller zarr store, not the live
  `.zip` path, which never serializes `art` at all).

- **C6 (RE-TARGET the warm-swap goal). Swap-IN dominates, not the mosaic rewrite.** Materializing the next
  well re-runs arPLS+L2 preprocessing over every cell, napari `setImage`s the ~700 MB mosaic+overview, and
  fires UMAP/t-SNE precompute (`explore_window.py:1618`) — none of which `to_persisted()` (a swap-*out* cost)
  reduces. **Fix:** M2's benchmark measures **swap-out and swap-in separately**; the `<500 ms` target is
  against the swap-IN floor. To actually hit it, **cache the built `art` for the resident well and/or
  short-circuit the rebuild when `band_results` token is unchanged** — the mosaic-rewrite skip is necessary
  but not sufficient.

- **C7 (invariant — ADD TO M2/M4). Scratch persist-before-commit.** `_apply_session` calls
  `commit_session_scratch()` which deletes the previous well's extracted `bf_path`; `write_session_zip`
  re-reads `bf_path` to re-embed the mosaic. **Pin the invariant:** a swap-out's persist must fully complete
  (re-reading the still-live scratch) before the next load's commit drops it; a warm swap-out that skips the
  mosaic rewrite must guarantee the well's `.zip` already holds its bytes. Add a swap-out→swap-back
  re-save test.

### Corrected milestones

- **M1 — container + handles + 1-well import + C1 spine→`_art` propagation.** `Experiment`/`WellHandle`
  (Qt-free, unit-tested); wrap a legacy session as a 1-well experiment (round-trip w/ art identity); **and
  fix C1** so the spine keys reach `self._art`. No swap yet. *(C1 could alternatively ship as a tiny
  standalone Phase-0b commit before M1 — decide when planning M1; it is small and unblocks every consumer.)*
- **M2 — activate/evict swap** (mutate-in-place reload) **+ C2 transient-state capture-to-handle
  (correctness) + C3 in-flight-worker quiesce + dirty-guard + C7 scratch invariant + C6 separated
  swap-out/swap-in timing benchmark** on Herb's session.
- **M3 — persistence:** experiment index file + `sample_meta` + identity persistence + (optional) `.zip`
  schema bump touching **both** version constants + migrate-on-read; round-trip tests. (NOT `batch_id`/raw.)
- **M4 — warm-swap performance** (per-well `art` cache / token short-circuit + `to_persisted()` mosaic-skip)
  + per-well singleton keying (embedding cache, scratch, exclusions log) + **C4 pooled-identity guard**.

## Milestones (superseded — see "Corrected milestones" above)

- **M1 — container + handles + 1-well import.** `Experiment`/`WellHandle` (Qt-free, unit-tested); wrap a
  legacy session as a 1-well experiment; round-trip test (import → the sole handle → back to today's load
  path with art identity). *No swap yet.* Lowest risk, unblocks everything.
- **M2 — activate/evict swap** reusing the existing load path; dirty-guard; **measure real swap timing on
  Herb's session** (the A6 acceptance test: target warm-swap < 500 ms after the M4 optimization; cold-swap
  documented). Two synthetic wells first, then real.
- **M3 — persistence:** experiment index file + `.zip` schema bump so `experiment_id`/`well_id`/`batch_id`
  round-trip; migrate-on-read for legacy bundles; round-trip tests.
- **M4 — warm-swap `to_persisted()` + `PERSISTED_KEYS`** (skip the mosaic rewrite) + per-well singleton
  keying (embedding cache, scratch, exclusions). Hit the <500 ms target.

M1→M2→M3→M4 is the order. Phase 2 (the Experiment tab UI) sits on M1–M3.

---

## Risks & how each is handled

| Risk (recon) | Handling |
|---|---|
| Identity-published `_state`/`_art` → naive re-point strands windows | **Mutate the one AppState in place** (reuse load path); never reassign the published handle. |
| No serialize-without-zip path → full 700 MB rewrite per swap | M4 `to_persisted()` captures only small state; heavy arrays stay on disk in the well bundle. |
| Memory (A0) | Solved by design — one well resident; footprint = today's single-session cost, which already works. |
| Per-process singletons collide on pooling | M4 per-well keying. |
| Spine columns not persisted | M3 schema bump. |
| Unsaved edits lost on swap (no QUndoStack) | Dirty-guard confirm before swapping away. |

---

## RAM ceiling — DECIDED (Herb delegated the call, 2026-07-20)

- **Materialize ONLY the active well; no neighbor prefetch (M1–M4).** Peak RAM stays bounded to a single
  session's cost — the same footprint the app already carries today on the 1.6 GB session, so no new ceiling
  is introduced and nothing regresses. This is the robust default (correctness + a known-good footprint) and
  it keeps the swap logic simple (one resident well, mutate-in-place).
- **Neighbor prefetch is explicitly deferred** and only reconsidered *if* real swap timing (measured in M2)
  proves too slow AND the warm-swap `to_persisted()` optimization (M4) doesn't close the gap. Prefetch would
  roughly double peak RAM (2 wells), so it would ship behind a config flag, default off. Not needed for a
  correct, usable Phase 1.
- The M2 swap-timing benchmark still runs (to size the warm-swap work), but it is an **acceptance/telemetry**
  measurement, not a RAM go/no-go — the footprint question is settled by the one-well-resident design.
