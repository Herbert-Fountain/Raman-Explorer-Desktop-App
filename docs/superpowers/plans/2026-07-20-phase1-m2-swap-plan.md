# Phase-1 M2 — Active-well swap (Implementation Plan)

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development. Checkbox steps.
> Execute on `feat/phase1-container`. **This modifies the CORE session-load path — higher risk than the
> additive Phase-0/M1 work. Every task is TDD + must keep the full fast suite green; the coordinator runs
> the offscreen `gui_capture` boot-check after the wiring task.**

**Goal:** Switching the active well reuses the existing single-session load path (mutate the ONE shared
`AppState` in place), **without** contaminating the destination well — no stale keys, no named-group/view
reset, no in-flight worker applying well-A's result onto well-B, no scratch-race with an in-flight save.

**Architecture:** `Experiment.activate(well_id, driver)` orchestrates: dirty-guard → block on in-flight save →
quiesce in-flight compute workers → snapshot the current well's transient Explore state into its `WellHandle`
→ `driver._load_session_path(next.bundle_path)` (the verbatim existing load) → restore the next well's
snapshot after its band-build settles → set active + record swap timing. Grounded in the M2 recon (design
doc `specs/2026-07-20-phase1-container-design-decisions.md`, corrections C2/C3/C6/C7).

**Tech Stack:** Python 3.14, PySide6/qtpy, `qt_worker`, pytest (`RAMAN_SYNC_COMPUTE=1` for deterministic
inline compute). No new deps.

---

## REVISED after design-review (2026-07-20) — READ THIS FIRST

A 2-persona design-review (architect + correctness) verdict **reconsider**: the architecture is sound but the
plan as written would ship **two production-only contamination bugs invisible to the sync tests**. Both are
fixed below; the tasks are amended accordingly. **Herb's 3 decisions** are folded in.

**BLOCKER-FIX A — the swap's load MUST produce a fully-built art BEFORE restore.** In production
`_load_session_path` kicks an **async** `autobuild()` (`targeting_session.py:666`, not `sync=True`) that returns
*before* the band-build completes; the band-build `_apply` later WIPES `_groups`/`_gated`/`_gate`
(`explore_window.py:1616-1617`). So restoring right after `load()` returns → the trailing async build erases
it. **Fix:** the driver adapter's `load` = `_load_session_path(path)` **then `autobuild(sync=True)`** — the
sync build supersedes the pending async one (`explore_window.py:1487-1499`) and its inline `_apply` does the
wipe *before* restore. **Post-condition of `driver.load`: "art for the destination well is fully built on
return."** (This single fix also resolves BLOCKER-FIX B's stuck guard.)

**BLOCKER-FIX B — quiesce must not bare-cancel the band-build.** `cancel_group("band-build")` suppresses the
build's `_apply`, but `_apply` is the ONLY place `_build_busy['on']` is reset (`explore_window.py:1523`), so
after a cancel it is stuck `True` → the destination `autobuild()` sees `on==True`+async, sets `pending` and
**returns without building** (`:1481-1486`) → Explore keeps showing the OLD well. **Fix:** add
`ExploreWindow.cancel_build()` that cancels the in-flight build task AND `self._build_busy['on']=False` +
`self._ex_hide_busy()`; `quiesce_workers` calls THAT for the band-build (not a bare `cancel_group`).

**TEST-STRATEGY FIX — do not rely on `RAMAN_SYNC_COMPUTE=1` alone.** Both blockers pass green under sync
compute. Add async-simulating tests: (a) cancel an in-flight band-build via `cancel_build()`, trigger
`autobuild()`, assert it ACTUALLY rebuilt (`built_from` changed); (b) drive a load whose band-build `_apply`
fires AFTER restore and assert `_groups` survives. **Test the real adapter** (forced-sync rebuild, pumped save-
wait, `cancel_build`), not only the pure orchestration against a stub.

**Herb's decisions (2026-07-20):**
- **Q1 = group + cancel** (with BLOCKER-FIX B's `cancel_build`, not a bare `cancel_group`, for the band-build).
- **Q2 = restore exactly as left.** The review confirms restoring the `_gated` **membership set** (already
  captured) is what re-gates cells — every downstream consumer reads `_gated`, not the polygon. So restore =
  repopulate `_gated`/`_groups`/`_axis_state`/`_view_mode`/`_heat` + force `_gate['mode']='idle'` + call the
  redraws (`_redraw_bf_fills` + `_recompute_scatter` + `_highlight_gated`) + redraw the polygon OUTLINE from
  `verts` via the existing rebuild-from-verts path (`explore_window.py:1204-1211`). Correctness-cheap.
- **Q3 = FULL non-blocking progress UI for the mid-save wait.** The wait MUST pump the event loop
  (`QApplication.processEvents` / a `QEventLoop`) — a plain blocking wait DEADLOCKS because `_saving` clears in
  a main-thread queued callback (`targeting_session.py:390`). On top of that required foundation: a non-modal
  "Finishing save…" progress indicator + a **timeout that ABORTS the swap** (leave the active well unchanged,
  never swap into a half-written well).

**WORKER-QUIESCE ROBUSTNESS (minor).** The forced-sync destination rebuild (Fix A) guarantees the destination
art is freshly built (overwriting any stale worker apply), and `quiesce_workers` cancels the known groups
(band-build via `cancel_build`, embed, ask, group-stats, field-recon, shape_clusters). To stop the denylist
drifting as new workers are added, **add a guard test** that enumerates all `group=` keys + un-grouped
`run_task` call-sites that write savable `_state`/`_art`, asserting each is either quiesced or documented safe.
(A per-swap epoch stamp on every provenance-writing `on_done` — drop-on-mismatch — is the fully fail-safe
design; recorded as future hardening, not required now given the forced-sync rebuild.)

**TASK 2 (state-bleed) — VERIFIED SAFE, keep as characterization.** The review confirmed `_restore_*` is
wipe-then-restore (`targeting_session.py:493-508,520-525`), so a load does NOT bleed A's `band_results`/
`stitch`/`fl` into B. Task 2's test will PASS (document, no fix expected) — but WIDEN its probe to `stitch`+`fl`,
not just `band_results`.

**Verdict path:** apply BLOCKER-FIX A + B + the async tests + Herb's Q1-Q3 → the plan is executable.

---

## Key seams (from recon — anchors to `main`+branch)

- **Swap-in entry:** `targeting_session.py::_load_session_path(path)` (`:1250-1256`) — sync, composes
  `_read_session`+`_apply_session`, mutates the one shared `_state` in place. **Reuse verbatim.**
- **Driver handle:** `_targeting_window_obj` (`napari_explorer.py:1277`); harness exposes it as
  `objs["targeting_window"]`.
- **Worker cancel:** `qt_worker.Task.cancel()` (`:181`), `run_task(..., group=X)` auto-cancels the prior in
  that group (`:261-266`); a cancelled task's `on_done` **never fires** (suppression = what we need). **No
  public `cancel_group`/enumerate** — add a helper.
- **Un-grouped Explore workers (the hazard):** band-build (`explore_window.py:1720`, only a same-window
  `_build_busy` guard) and embeddings precompute (`embedding_runner.py:129`). Grouped-and-safe:
  group-stats/ask/field-recon/shape_clusters.
- **Transient Explore state WIPED on rebuild:** `explore_window.py:1616-1617` clears
  `_sel`/`_groups`/`_gated`/`_gate` inside band-build `_apply`. Attrs: `_sel`,`_groups`,`_gated`,`_gate`,
  `_axis_state`,`_view_mode`,`_heat` (`:2246-2264`). Snapshot only `_gate["verts"]`/`mode` (not live
  pyqtgraph items).
- **Dirty-guard pattern:** `dialogs.confirm(owner, text, destructive=True)` (`dialogs.py:210`), as used by
  the re-segmentation confirm (`targeting_segmentation.py:230-241`). Dirty flag: `_state.get("_dirty")`
  (covers group edits via the bridge mark_dirty).
- **Scratch race (C7):** `_apply_session` commits scratch at `:1180` (deletes prev well's `bf_path`);
  `write_session_zip` re-reads `bf_path` (`session_io.py:363`). In-flight save is async
  (`targeting_session.py:412`, flag `_state["_saving"]`). **Persist fully, block on `_saving`, THEN load.**
- **Test seam:** unbound `_apply_session(ns, bundle)` against a `SimpleNamespace` + fake bundle dict
  (`test_targeting_window.py:1221`) for state-bleed; offscreen `RAMAN_SYNC_COMPUTE=1` ExploreWindow
  (`test_explore_window.py:111`) for the transient-state round-trip.

---

## Task 1: `qt_worker.cancel_group()` + group the un-grouped Explore workers (C3 enabler)

**Files:** Modify `src/raman/core/qt_worker.py` (+test); Modify `src/raman/app/explore_window.py:1720`,
`src/raman/analysis/embedding_runner.py:129` (add `group=`).

- [ ] **Step 1 — failing test** (`test_qt_worker.py`): with `RAMAN_SYNC_COMPUTE` off, start a task in
  `group="g"` that blocks on an event; call `qt_worker.cancel_group("g")`; assert the task's `cancelled`
  is set and its `on_done` never fires. And `cancel_group("nonexistent")` is a no-op.
- [ ] **Step 2 — run, expect FAIL** (`AttributeError: cancel_group`).
- [ ] **Step 3 — implement** `cancel_group(name)` in qt_worker: look up the group's current task in the
  private `_current_group_task` map (`:80`) and `.cancel()` it; guard missing group. (Read the real
  private structures first; keep it consistent with how `run_task(group=)` supersedes at `:261-266`.)
- [ ] **Step 4 — give band-build + embed-precompute a group.** Add `group="band-build"` to the
  `run_task` at `explore_window.py:1720` and `group="embed-precompute"` to `embedding_runner.py:129`.
  Verify their existing `_build_busy`/coalescing behavior is preserved (a superseding same-group task
  cancels the prior — which is the SAME intent as `_build_busy`; keep `_build_busy` as the in-window guard).
- [ ] **Step 5 — run** scoped tests (`test_qt_worker.py` + `test_explore_window.py`); PASS.
- [ ] **Step 6 — commit** `feat(qt_worker): cancel_group() + group the Explore band-build/embed tasks`.

## Task 2: State-bleed guard — prove (or fix) that a load resets stale savable keys

The recon flags that `_apply_session` may leave well-A's savable keys resident if well-B's bundle lacks
them. The `_restore_*` pipeline is documented to "wipe-then-restore" (`targeting_session.py:493-499`) — this
task PROVES it (and fixes any gap) so a swap can't bleed state.

**Files:** Test `test_targeting_window.py`; Modify `targeting_session.py` only if a gap is found.

- [ ] **Step 1 — failing/characterization test:** build fake bundle A (sets `stitch`, `fl`, `band_results`)
  and bundle B (omits them); `_apply_session(ns, A)` then `_apply_session(ns, B)`; assert `ns._state` has
  B's values and **none of A's stale** `stitch`/`fl`/`band_results`. Run it — if it PASSES, the wipe-first
  discipline already holds (document that; no code change). If it FAILS, that is a real bleed.
- [ ] **Step 2 — if it failed:** add a pre-apply reset of the SAVABLE_KEYS the `_restore_*` methods don't
  unconditionally clear (or make the specific `_restore_*` unconditional), narrowest fix. Re-run → PASS.
- [ ] **Step 3 — mutation-check** (only if a fix was needed): removing the reset reintroduces the bleed.
- [ ] **Step 4 — commit** `test(session): a load resets stale savable keys (no cross-well bleed)` (+`fix(...)`
  if needed).

## Task 3: Snapshot/restore the transient Explore state (C2)

**Files:** Modify `src/raman/app/explore_window.py` (+`test_explore_window.py`).

- [ ] **Step 1 — failing test** (offscreen, `RAMAN_SYNC_COMPUTE=1`): open ExploreWindow, build well-A art,
  set `_groups={1:"live"}`, `_axis_state={"x":"band_a","y":"area"}`, `_heat={...}`; call
  `snap = win.capture_transient_state()`; assert `snap` is a plain (Qt-free, deep-copied) dict with those
  values; rebuild (which clears them); call `win.restore_transient_state(snap)`; assert `_groups`/
  `_axis_state`/`_heat` are back. Snapshot must NOT hold live pyqtgraph handles (assert it pickles/deepcopies).
- [ ] **Step 2 — run, expect FAIL** (methods missing).
- [ ] **Step 3 — implement** `capture_transient_state()` → deep-copies `_groups`, `_axis_state`,
  `_view_mode`, `_heat`, `_sel`, `_gated` (as a list), and `{"mode": _gate["mode"], "verts": _gate["verts"]}`
  (NOT the line/dots/roi item handles). `restore_transient_state(snap)` → repopulates those attrs in place
  and re-applies the axis/heat/group visuals via the existing setters (read how `_axis_state`/`_heat`/
  `_groups` are applied at `:799`/`:785-799`/`:1176-1180` and call those, don't duplicate). Restoring the
  gate re-draws from `verts` via the existing gate-rebuild path if present; if not, restore verts only and
  leave re-draw to the next interaction (note the limitation).
- [ ] **Step 4 — run** → PASS. **Mutation-check:** dropping `_groups` from capture makes the round-trip test RED.
- [ ] **Step 5 — commit** `feat(explore): capture/restore transient view+group state (Qt-free snapshot)`.

## Task 4: The swap orchestration (`Experiment.activate`) + dirty-guard + save-block + timing (C6/C7)

**Files:** Modify `src/raman/session/experiment.py` (add the orchestration, but keep the swap MECHANICS
injectable so it stays testable) (+`test_experiment.py`); a thin wiring point in `napari_explorer.py`/
`targeting_window`.

- [ ] **Step 1 — failing test** (headless, injected fakes): a `driver` stub exposing `load(path)` (→ records
  calls), `is_saving()` (→ False), `is_dirty()` (→ False), `confirm()` (→ True), `quiesce_workers()`,
  `capture()`/`restore(snap)`. Build an `Experiment` with wells A (active) and B, each with a `bundle_path`.
  Call `swap_active(exp, "B", driver)`; assert order: `is_dirty`→(confirm if dirty)→`is_saving` wait→
  `quiesce_workers`→`capture` (stored on A's handle)→`driver.load(B.bundle_path)`→`restore` (B's stored snap
  or None)→`exp.active_well_id=="B"`; and a returned timing dict has `out_ms`/`in_ms`. Dirty case: `is_dirty`
  True + `confirm` False → NO load, active unchanged.
- [ ] **Step 2 — run, expect FAIL.**
- [ ] **Step 3 — implement** `swap_active(exp, well_id, driver)` as a **pure orchestration** over the injected
  `driver` protocol (so it is unit-testable without Qt): dirty-guard (`if driver.is_dirty() and not
  driver.confirm(...): return None`), block until `not driver.is_saving()` (bounded wait), `driver.quiesce_workers()`,
  `exp.active.handle_transient = driver.capture()`, time `driver.load(next.bundle_path)` split into out/in,
  `driver.restore(next.handle_transient)`, `exp.set_active(well_id)`; return timing.
- [ ] **Step 4 — implement the real `driver`** as a thin adapter binding the protocol to `_targeting_window_obj`
  (`load`=`_load_session_path`, `is_saving`=`_state.get("_saving")`, `is_dirty`=`_state.get("_dirty")`,
  `confirm`=`dialogs.confirm`, `quiesce_workers`=`cancel_group` for band-build/embed/ask/group-stats/
  field-recon/shape_clusters, `capture`/`restore`=the ExploreWindow methods from Task 3). Keep the adapter a
  small class in the app layer, unit-tested against a fake window.
- [ ] **Step 5 — run** scoped tests → PASS. **Mutation-check** the dirty-guard (confirm-False still swaps → RED).
- [ ] **Step 6 — commit** `feat(session): active-well swap orchestration (guarded, worker-quiesced, timed)`.

## Task 5: Real-swap timing + one offscreen end-to-end swap test

**Files:** `test_explore_window.py` (or a new integration test) + a `scripts/bench_swap.py`.

- [ ] **Step 1 — offscreen swap round-trip** (`RAMAN_SYNC_COMPUTE=1`): construct the window set with two
  small fake bundles A/B; set named groups on A; swap to B then back to A; assert (a) no state bleed on B
  (B's ids, not A's), (b) A's named groups are restored on swap-back, (c) no exception. This is the C2/C3
  correctness proof at the real-window altitude.
- [ ] **Step 2 — `scripts/bench_swap.py`** (manual, not CI): on Herb's 1.6 GB session, load it as a 1-well
  experiment, and time a self-swap (reload) reporting **swap-out vs swap-in** ms separately (per C6 — swap-in
  dominates). Print, don't assert.
- [ ] **Step 3 — commit** `test(explore): offscreen active-well swap round-trip + swap bench script`.

## Final verification (coordinator)

- [ ] Full fast suite + `test_codebase_metrics` green.
- [ ] Offscreen `gui_capture --scenario coverage` boot-check (Task 4 wires the app layer — a construction change).
- [ ] Run `scripts/bench_swap.py` on the real session; record swap-out/swap-in ms in the design doc (feeds
      the M4 warm-swap decision — if swap-in is already acceptable, M4 may be deprioritized).
- [ ] RESEARCH_NOTEBOOK entry: the active-well swap and its contamination guards (affects which cells/groups a
      user sees per well).

---

## Self-review notes

- **Coverage of the design-review corrections:** C2 (transient capture) → Task 3+4; C3 (worker quiesce) →
  Task 1+4; C6 (swap-in-dominated timing, measured separately) → Task 5; C7 (scratch/save ordering) → Task 4
  (block on `_saving` before load). Stale-key bleed → Task 2.
- **Risk controls:** the orchestration is a pure protocol over an injected `driver`, so its logic is unit-
  tested without Qt; only the thin adapter touches the real window, exercised by the offscreen test + the
  coordinator boot-check. Nothing rebuilds the visual surface differently — the swap reuses the proven load
  path verbatim.
- **Deferred to M3/M4:** persistence of the captured transient state to disk (M3 — Task 3 keeps it in the
  in-memory handle); warm-swap perf (M4 — the per-well `art` cache / token short-circuit, informed by Task 5's
  numbers); per-well singleton keying + pooled-identity guard (M4).
- **Open for the design review:** is grouping band-build/embed (Task 1) safe w.r.t. their existing coalescing,
  or does it change refresh semantics? Is restoring `_gate` from `verts` alone sufficient, or must the gate be
  re-applied to re-gate cells? Does blocking on `_saving` need a timeout/UX (a long save would freeze the swap)?
