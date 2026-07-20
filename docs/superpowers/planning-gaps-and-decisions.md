# Planning gaps & decision register (2026-07-15)

> **AMENDED (2026-07-19):** several gaps/decisions here are updated by
> `docs/superpowers/specs/2026-07-19-ml-plan-revision-and-chemical-priors.md` (the current canonical
> ML-plan layer). Note also that the `docs/planning-consolidated` branch this register refers to no
> longer exists — the companion specs live on `main` now.

Output of a three-lens completeness audit (integration/execution, within-plan, scientific/domain)
across all the plate/ML/zarr planning artifacts. Two parts: **(A)** a prioritized gap log with a
disposition for each; **(B)** a decision register for the deferred/`🔒` decisions scattered across
the docs; **(C)** the short list of decisions only Herb can make. Completeness read of the existing
plans: **~80%** — strong enough to start (zarr Z1), but the migration/failure and decision clusters
must close before the default flips (zarr Z6) or the plate layer freezes (retrofitting onto real
acquired data becomes impossible after that).

---

## Resolutions (confirmed by Herb, 2026-07-15)

- **D1 canonical spectrum:** canonical = **`mean(preprocess(points))`**; unify all three code paths
  to it, record the aggregation operator in the ML run manifest, and run `preprocess(mean)` as a
  **sensitivity check** (does live/dead hold?). Resolve before the ML baseline trains.
- **D2 batch_id:** required, prompted field **tied to the Seed/prep event** (not an experiment-wide
  default); warn when wells span multiple days but share a batch_id; log the batch map in every run
  manifest. Roadmap: batch 2 = biological replicate of batch 1 (unlocks LOBO), batch 3 =
  replicate / first variation; deep-model & generalization claims unlock at **≥2–3 batches with the
  classical zoo plateaued** (exact N is Herb's call, tracked as a living milestone).
- **D3 equivalence gate:** made **loop-runnable on real data** — `verify_zarr_equivalence.py`
  (temp-only writes, read-only real sessions, art-and-stat parity + RSS/timing to the notebook).
  See `ralph-execution-protocol.md` §4 and zarr plan Z2.2.
- **D4 Ralph coordination:** point the loop at the reviewed zarr/plate plans; **retire the
  overlapping `ARCH_BACKLOG` C2/A6 tracks**; reconcile the backlog's stale state (`main()`=827).
- **D5 `🔒` sign-offs:** L2 near-zero-norm floor = add epsilon + verify on real data;
  provenance/staleness signature = unify to one; domain constants = Fixable-Blue 532 nm separation
  **already confirmed by Herb**, 24-well growth area = confirm from the plate spec sheet (no
  fabrication).
- **Autonomous-execution gate handling:** at `🔒` judgment gates the Ralph loop uses a
  **two-persona substitute** (professional developer + research-ML/data-scientist) with a
  **Herb-persona tiebreaker** on disagreement (rigor + delayed gratification + scientifically
  defensible). Personas are **vision-capable** (they view offscreen renders to bless goldens, run **batched, not
  per-iteration**); only **real domain facts / empirical measurements** queue for Herb. **Safety —
  no blind reviews:** before judging, each persona must *confirm receipt* of the actual review
  materials; a missing/uncapturable artifact makes "build the capture" the next task, not a
  rubber-stamp. Full protocol: **`ralph-execution-protocol.md`** (§2a).

---

## A. Gap log (prioritized)

**Disposition key:** `HERB` = needs Herb's decision · `PLAN` = fold a task/test into a named plan ·
`REG` = tracked in the register below.

> **`PLAN` items are now folded in** — see the **"Gap-fix addenda (2026-07-15)"** section at the end
> of `plans/2026-07-15-zarr-transition-plan.md` and `plans/2026-07-15-experiment-plate-ml-program-plan.md`,
> each cross-referenced back to the gap# here.

### P0 — close before starting the affected work

| # | Gap | Disposition |
|---|---|---|
| 1 | **Branch topology broken for an executor.** Docs *used to* live on 3 diverged branches (`docs/plate-ml-specs`, `docs/planning-consolidated`) with `main` past the cited line numbers. | ✅ **RESOLVED (2026-07-20):** all the plans + specs are on `main` now; both old branches are gone. Every plan header and the ralph protocol updated to say "execute on a fresh branch off current `main`." Only remaining care: cited line numbers may have drifted as `main` advanced — re-derive them against the current files before relying on them. |
| 2 | **A6 AppState persistence boundary is unbuilt and unowned.** The plate's lazy per-well handles + the A5 swap-serialization + zarr bridge B.4 all need `AppState.to_persisted()/from_persisted() + PERSISTED_KEYS` — which doesn't exist and is no Phase-0 task. Without it, a well swap silently shows the previous well's ~35 widget values. | PLAN (add A6 as an explicit plate Phase-1 prerequisite; reconcile A5+A6 into one `PERSISTED_KEYS` contract; key-set guard on the REAL AppState). |
| 3 | **Canonical per-cell spectrum is unresolved AND already inconsistent in code.** `analysis_ingest` ships `preprocess(mean(points))`; the nucleus/cyto paired test uses `mean(preprocess(points))`; the ML tab adds a 3rd (pooled tokens). The ML manifest records the preprocessor but *not* the aggregation → a model isn't reproducible-to-number. "Not frozen in the format" hides that it's already frozen *differently* in every published number. | **HERB** + PLAN (ratify one representation before the ML baseline trains; add aggregation to the manifest; add a relationship test). REG #1. |
| 4 | **`batch_id` default erases batch structure + no acquisition capture.** Default "one batch per experiment" will silently label a multi-day plate as single-batch, defeating the LOBO honesty the whole ML validity story rests on. Can't be reconstructed after acquisition. | **HERB** + PLAN (prompted required field tied to the Seed/prep event; warn when wells span days but share a batch_id; log the batch map in every run manifest). REG #2. |
| 5 | **No 2nd/3rd-batch acquisition roadmap.** Every ML validity claim gates on ≥2–3 batches, but acquiring them — the actual bottleneck — is unplanned and unowned. | **HERB** (a first-class data-acquisition roadmap: how many, what varies vs replicates, the N-cells trigger, when). REG #3. |

### P1 — close before the default flip / plate freeze

| # | Gap | Disposition |
|---|---|---|
| 6 | **Concurrent edits + Ralph loop.** 3 plans + the active `ARCH_BACKLOG` Ralph loop all edit `session_io`/`targeting_session`/`pointlist_results` with no coordination; the loop's state file even contradicts real code (narrates `main()`=1091 via a decomposition that didn't happen; real=827). | **HERB** (pause or carve the Ralph loop for the migration; reconcile/retire ARCH_BACKLOG). REG #5. |
| 7 | **Equivalence-gate data access.** The crown-jewel real-session proof needs Herb's untracked 1.65 GB `.zip`; the plan's exit criteria are unsatisfiable off his workstation. | **HERB** (AWS golden box / a large redistributable synthetic proxy / explicit Herb-gated checkpoint). REG #4. |
| 8 | **v1 store never stamps `experiment_id`/`well_id`/`batch_id`** — the bridge's own load-bearing rule (B.5.3) has zero implementing task in the zarr plan. | PLAN (Z1.4 sub-task + round-trip test). |
| 9 | **Legacy `.zip` → v2 bundle-shape migration orphaned** by cancelling the `.zip` v4 gate — `migrate_zarr` only evolves the *store*, not an imported v3 bundle. | PLAN (keep a bundle-level migrate hook in the `.zip` importer). |
| 10 | **The central "v1 opens under v2, rebuilds identical art" invariant has no scheduled test.** | PLAN (a `migrate_zarr` v1→v2 art-and-stat equivalence task, plate Phase 1). |
| 11 | **No corrupt/partial-read, sha256-fail-on-load, or missing-referenced-store handling** for `.rmz` / the plate index. | PLAN (read-path failure tests). |
| 12 | **Rollback/recovery absent once `.rmz` is default.** No `.bak` of the original on first upgrade; "newer schema" is warn-only (should hard-refuse); no downgrade path. | PLAN (add as zarr invariants). |
| 13 | **`zarr`+`numcodecs` cp314/Windows wheel audit missing** before promoting them to core deps (numcodecs has C extensions; source install is the only path). | PLAN (extend the A10 wheel audit to zarr before Z6.2). REG #12. |
| 14 | **A0 memory-model spike (Task 0.4) has no numeric RSS pass threshold** — "record numbers" isn't a GO/NO-GO. | PLAN (concrete RSS budget on Herb's machine). |
| 15 | **"Out-of-core" goal largely deferred + unmeasured** — BF/FL can't; band_results stays whole-loaded; no perf bound. | PLAN (restate the v1 goal honestly + add a load-RSS/timing bound to Z4). |
| 16 | **Cross-cutting objects owned by no phase:** `batch_id` entry UI, the ctx/variable-picker contract (Phase 3→4 coupling), the color registry (used Phase 2/3, created Phase 4). | PLAN (pull the shared contracts into Phase 1; add a "created-by/consumed-by" owner table). |
| 17 | **Measured-vs-requested position capture conflated.** The WITec round-trip carries *no* XY; Task 0.5 threads *requested* positions and calls them measured → re-introduces the region-mislabel it's meant to fix. | PLAN (a Phase-0 investigation: does the WITec export report measured XY at all? If not, `provenance_complete=False` and gate region features out). |
| 18 | **Legacy in-memory session → Experiment container construction unspecified** (the "1-well experiment" degenerate case). | PLAN (a legacy-import task: `.zip` → AppState → adopt a v1 `.rmz` well store → register as the sole WellHandle). |
| 19 | **7 data-model prerequisites** (canonical provenance/staleness signature — two incompatible `built_from` schemes today; id-keyed obs; single `Cell` construct) are deferred by the 1:1 port but assumed present by the plate/ML specs. | **HERB**/PLAN (schedule the load-bearing ones before the default flip, or record the risk). REG #15. |
| 20 | **Well-vs-batch replication doctrine inconsistent** — stats §10.2 blesses well-level as "population"; ML §7 says only batch-level generalizes. Under the one-batch default a scientist can publish a single-batch "population" claim. | PLAN (unify: the stats advisor applies the same batch-awareness / n_batches==1 caution). |
| 21 | **Unstained-control well-group not enforced in plate design** — the stain-artifact loop hard-requires it; can't retrofit. | PLAN (design-time warning in the Experiment tab when a plate lacks unstained controls). |
| 22 | **Multi-week incremental acquisition vs whole-file rewrite unreconciled** — a growing plate rewritten whole on every well-completion over weeks is unbudgeted I/O + a crash-exposure window on expensive data. | **HERB**/PLAN (analyze per-well durability; the bridge's separate per-well stores already enable sealing a completed well). REG #6. |
| 23 | **ML split-choke-point invariant only partially guarded in Phase 0** — Task 0.9 tests batch-grouping + FL-leak, not the scaler/feature-selection in-fold. | PLAN (extend Task 0.9 to all classical-baseline fitting steps). |

### P2 — track, close opportunistically

| # | Gap | Disposition |
|---|---|---|
| 24 | QC-gate thresholds risk circular fit-and-check on one adjudicated set. | PLAN (split threshold-setting vs held-out validation set). |
| 25 | Z2.1 fixture under-covers original-bytes colour image + stitch tiles. | PLAN (add a real encoded colour image + a multi-tile stitch case). |
| 26 | Review-added ML invariants (SSL leak, data-sufficiency, calibration/conformal) ship without scheduled guard tests. | PLAN (invariant→guard-test map in the Phase 4/5 stubs). |
| 27 | Phase 4 fully serialized behind Phase 3; the "pull the ctx contract into Phase 1" mitigation is unscheduled. | PLAN (schedule it, or state serial is accepted). |
| 28 | Derived-field recompute on late metadata/timeline edits unspecified. | PLAN (recompute-on-read vs invalidate-and-warn, tied to a staleness signature). |
| 29 | Domain constants asserted not confirmed (24-well area ~1.9 cm²; Fixable-Blue 532 nm separation). | **HERB** sign-off. REG #13. |

---

## B. Decision register

Every open/`🔒` decision, so none is silently resolved by "whoever hits it first." **★ = affects
published numbers → needs Herb sign-off before the code path that bakes it in ships.**

| # | Decision | Owner | ★ | Current default / leaning | Blocks |
|---|---|---|:--:|---|---|
| 1 | **Canonical per-cell spectrum** (`preprocess(mean)` vs `mean(preprocess)` vs pooled tokens) | Herb | ★ | *inconsistent today* (analysis = `preprocess(mean)`; paired test = `mean(preprocess)`) | ML baseline (Task 0.9), stats |
| 2 | **`batch_id` acquisition-capture policy** | Herb | ★ (validity) | "one per experiment" (unsafe) | plate Phase 1, ML |
| 3 | **2nd/3rd-batch acquisition roadmap** (count, design, N-cells trigger) | Herb | — | unplanned | ML Phase 5 |
| 4 | **Equivalence-gate data access** (AWS box / synthetic proxy / Herb-gated) | Herb | — | undecided | zarr Z3/Z6 |
| 5 | **Ralph-loop coordination** during the migration (pause / carve tracks) | Herb | — | active loop, conflicts | zarr/plate execution |
| 6 | **Store type for multi-week durability** (ZipStore-only vs directory autosave vs per-well sealing) | Herb/impl | — | ZipStore-only (locked v1) but acquisition durability unanalyzed | plate acquisition |
| 7 | Experiment/Project **index format** (tiny zarr vs JSON sidecar) | impl | — | leaning tiny zarr | plate v2 |
| 8 | **HPO engine** (Optuna) | impl | — | Optuna recommended | ML Phase 4 |
| 9 | **Within-well summarization** (mean vs medoid) | Herb/impl | ★? | undecided | ML |
| 10 | **fl re-keying by cid** | impl | — | undecided | zarr/plate |
| 11 | **Classical pooled-vector form** (mean vs mean+dispersion vs MIL) | impl | ★ | undecided | ML Phase 4 |
| 12 | **zarr/numcodecs cp314 wheel availability** | impl (audit) | — | unverified | zarr Z6.2 |
| 13 | **Domain constants** (24-well area; Fixable-Blue 532 nm separation) | Herb | — | asserted | plate/ML |
| 14 | **L2 near-zero-norm floor** (ARCH E2 `🔒`) | Herb | ★ | deferred | before default flip |
| 15 | **Canonical provenance/staleness signature** (unify two `built_from` schemes) | impl/Herb | ★? | two incompatible schemes | before default flip |

---

## C. Decisions only Herb can make (the short list)

1. **Ratify the canonical per-cell spectrum** (#1) — it's already inconsistent in shipped code; every Group-Stats number and future model depends on it.
2. **`batch_id` capture policy** (#2) + **the 2nd/3rd-batch acquisition roadmap** (#3) — the real gating dependency for the entire ML program.
3. **How the equivalence gate runs off your machine** (#4) — AWS box, a big synthetic proxy, or a Herb-gated checkpoint.
4. **Coordinate the concurrent Ralph loop** (#5) — pause it or carve which tracks it must not touch while the zarr/plate migration owns those files.
5. **Domain-constant sign-off** (#13) + the **L2 floor** (#14) and **provenance-signature** (#15) `🔒` calls before the default flips.

Everything else in §A marked `PLAN` is a task/test to fold into the named plan — a mechanical
revision pass, not a decision.
