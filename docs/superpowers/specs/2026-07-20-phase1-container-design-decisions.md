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

## Milestones (each its own bite-sized plan when built)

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
