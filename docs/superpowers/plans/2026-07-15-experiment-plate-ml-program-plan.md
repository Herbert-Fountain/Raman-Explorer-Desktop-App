# Experiment/Plate + ML Tab — Program Implementation Plan

> **For agentic workers:** This is a **program plan** — a prioritized pre-development
> challenge list plus a phased decomposition into subsystem sub-plans. Each phase becomes its
> own detailed, bite-sized plan (via superpowers:writing-plans) when next to be built. Phase 0
> is detailed here because it gates everything. **Read on the `docs/planning-consolidated` branch**,
> where the companion specs live (see Task 0.0). Steps use checkbox (`- [ ]`) syntax.
>
> **Revised 2026-07-15 after a dual-perspective adversarial review** (developer + data-scientist
> lenses); see §D. The review found one missed P0 (memory model) and one P0 methodology gap
> (batch identity / honest LOBO); both are now folded into §A.

**Goal:** Turn the single-sample app into a plate-based, multi-sample platform with a modular
analysis surface and an ML tab that predicts fluorescent stains from single-cell Raman —
without a rewrite, without exceeding memory, and without shipping ahead of the integrity and
validity prerequisites.

**Architecture:** An `Experiment` container sits *above* today's `AppState`, holding **lightweight
per-well handles** (metadata + on-disk store refs + a small obs table); only the **active well**
(optionally +neighbours) is materialized into a full `AppState`, evicted on swap. Sample metadata
become per-cell columns; the ML tab consumes them through a governed split choke-point. Everything
keys on `(experiment, well, cell)` and carries an explicit **`batch_id`**.

**Tech stack:** Python 3.14 (floor 3.12), PySide6/napari/pyqtgraph, scikit-learn 1.8 (`Pipeline`
mandatory in-fold), **torch 2.11 + CUDA already installed** (cellpose backend), MLflow local
file-store for run tracking, new opt-in `ml`/`ml-export` extras.

**Companion specs** (all on branch `docs/planning-consolidated`; see `planning-gaps-and-decisions.md`
gap #1 — this branch must be rebased onto current `main` before execution so cited line numbers agree):
`specs/2026-07-14-experiment-plate-architecture-design.md`,
`specs/2026-07-15-ml-tab-design.md`, `specs/2026-07-09-per-cell-data-model-design.md`,
`research/2026-07-15-percell-image-token-lit-review.md`.

---

## A. Pre-development challenges (resolve before feature work)

Prioritized. **P0 = hard blocker.** Grounded in the current code; ★ = added/raised by the review.

> **Sequencing update (2026-07-15): the ZARR TRANSITION runs first** (`plans/2026-07-15-zarr-transition-plan.md`),
> which changes several challenges below. Per `specs/2026-07-15-zarr-to-plate-bridge-design.md` §C:
> **A3 (v4 migrate-on-read) is SUPERSEDED** by the zarr migration — do **not** build the `.zip` v4
> gate (Task 0.2); **A4 (scratch de-globalization) is mostly done by the zarr transition's Z4** —
> do not build Task 0.3 separately; **A0's out-of-core foundation and A6/A8's per-point storage
> slots are delivered by zarr**, leaving only the handle/evict layer and the measured-position
> *capture* as plate work.

### P0 — must be resolved first

**A0. ★ 24 resident `AppState`s won't fit in RAM (the load-bearing blocker).** `bf_img` is a full
`(H,W)` float mosaic; a single-well session is ~1.6 GB, so 24 materialized wells is tens of GB.
The container design, active-well swap, and pooled cross-well analysis all silently break at ~3–4
wells.
*Resolution:* the `Experiment` holds **lightweight per-well handles** (metadata + on-disk zarr/zip
ref + small obs table); materialize **only the active well** (optionally +neighbours) into a full
`AppState`, evict on swap; pooled cross-well analysis **streams from per-well stores**, never from
24 live `AppState`s. **Benchmark peak RSS with a real mosaic before committing the container
shape.** This decision precedes all Phase-1 work and interacts with zarr sequencing (A9).

**A1. ★ No batch identity → "honest LOBO" is undefined and currently unachievable.** There is no
`batch`/`replicate` concept anywhere in `src/`; the data is single-batch; the reference baseline
uses random cell-level `StratifiedKFold` (`livedead_ml_experiment.py:134`). "Grouped CV" conflates
*cell*-grouping (a multiple-instance leakage control) with *batch*-grouping (a generalization
estimate) — they are different guarantees.
*Resolution:* add an explicit **`batch_id`** to the data model (distinct from well/experiment — a
batch = one prep/day/operator run). The governed split choke-point selects the **coarsest available
grouping** and **refuses to emit a "generalization" metric when `n_batches == 1`**, labelling it
loudly *within-batch / optimistic*. Separate the two grouping concerns in code and docs. Cross-batch
claims are deferred until ≥2–3 batches exist.

**A2. `main()` has zero headroom against the 827-line function gate.** `napari_explorer.py:main`
= exactly 827 = `MAX_FN_LINES` (`test_codebase_metrics.py:17`). Any net line fails CI; a new mode
needs ~15–20.
*Resolution:* extract a cohesive block out of `main()` first (Task 0.1). Extract **enough for the
known Phase-2/4 additions with margin**, and adopt a delegator-table so each new tab adds ~1 line,
not 15–20. Ratchet the gate only deliberately, with a documented reason.

**A3. No session-format migration chain exists.** `read_session` is warn-only (`session_io.py:447-453`);
the v4 hook was earmarked, never built.
*Resolution:* build the v4 migrate-on-read gate first (Task 0.2), with round-trip tests, before any
plate bundle format.

**A4. Process-global session singletons assume one open session.** `_current_session_path`,
`_scratch_dir`, `_stale_scratch` are module globals; `commit_session_scratch()` deletes the
*previous* session's extracts (`session_io.py:63-85,173-183`), and `current_session_key()` hashes
one path. Multi-well loading would delete siblings' files and collide the Results embedding cache.
*Resolution:* per-well-keyed scratch + session key (Task 0.3).

**A5. Per-well UI/derived state lives in widgets, not `AppState` — and the swap strands it.**
~35 targeting widget values (`targeting_session.py:118-214`) **plus** Explore/Results per-well
state (gating thresholds, scatter-axis choices, selected bands, the active analysis art, the
embedding handle). A swap that only repoints `AppState` shows the previous well's values → **silent
cross-sample contamination**.
*Resolution:* swap-out serializes **all** per-well UI/derived state into the per-well handle;
swap-in restores/invalidates. Enumerate the Explore/Results fields the way A5 enumerates targeting's.
Add a **dirty-state guard**: confirm/auto-serialize before swapping away (mirroring the existing
re-segmentation confirm) — there is no `QUndoStack` in the app, so an unguarded swap is a new way to
lose unsaved edits.

**A6. ★ Swap latency is unbudgeted — a swap rebuilds the known startup bottleneck.** Startup is
5.5–8 s dominated by `Viewer()`+layer/overlay construction, not data load. A naïve swap tears down
and rebuilds the whole visual surface (BF ImageItem + all cell/point/FL overlay items) → seconds
per swap; a plate workflow swaps often.
*Resolution:* cache per-well **view state** (item lists / display dicts) so a warm swap re-attaches
rather than rebuilds; run the swap through `qt_worker` with a busy indicator so the UI never
freezes; set **<500 ms warm-swap** as a Phase-1/2 acceptance criterion; measure a real swap early.

**A7. The P0 integrity net gates anything touching spectra/gating/ingest.**
(`CODEBASE_HEALTH.md:432-438`.) The analysis surface and ML tab are on this path.
*Resolution:* land the open P0 items (id-keyed FL storage `REFACTORING_PLAN.md:191`; remaining
library prints `:223`) first, or scope feature work off the three god-functions until netted.

### P1 — prerequisites for the ML tab

**A8. Per-point provenance is reconstructed, not persisted, and Task 0.4 must not recompute on the
hot path.** `build_point_provenance` (`point_provenance.py:58`) derives xy/region/`r_ella`/medial-axis
on demand from the *outline* (re-sampled positions, not measured), mislabelling nucleus vs
cytoplasm; it has no production caller; `analysis_ingest.py:154-156` explicitly rejects per-build
provenance as "far too slow."
*Resolution:* (a) **capturing measured point positions at acquisition is a first-class Phase-0
task** (the WITec round-trip drops them — thread them from the export plan / a positions sidecar);
(b) compute-and-persist provenance **once at the ingest event**, cache on the art, and have
`build_art_from_merged` **read the cached table**, not recompute. Until measured positions land,
keep `provenance_complete=False` and gate spatial/region features out of any headline result.

**A9. No spectral-QC gate — and thresholds must be validated, not guessed.** Only cosmic-ray
despiking exists (`preprocess.py:52`, repairs, never rejects).
*Resolution:* build a per-spectrum QC gate (saturation/clipping, SNR, off-cell) inserted at ingest;
**set thresholds from a small hand-adjudicated set of real spectra**, report keep/drop rate + per-
reason counts on a real session, and **audit + version QC decisions per run** (mirror the cell-
exclusion choke-point) — not a silent filter.

**A10. New ML deps — split the extra; ONNX is optional and cp314-risky.** Present already:
torch/CUDA, sklearn, joblib. New core: `xgboost, skops, shap, safetensors`; HPO engine **Optuna**
(recommended, was unchosen). ONNX/onnxruntime is only for the optional portable-export path and its
cp314 wheels lag.
*Resolution:* two extras — `ml = [xgboost, skops, shap, optuna, safetensors]` (core, must resolve)
and `ml-export = [onnx, onnxruntime]` (optional, lazy imports). **Actually attempt cp314 resolution
per package before Phase 0** and record which have wheels; a missing wheel is a Phase-0 finding, not
a mid-task surprise.

### P2 — sequencing & hygiene

**A11. Sequence plate vs zarr migrations deliberately** — `session_zarr.py` (Phase-1 zarr, own
`SCHEMA_VERSION=1`) is unwired; a plate layers above zarr too. Recommend plate-over-zip (v4) first,
fold zarr in as the per-well store later (this also serves A0's on-disk handles).

**A12. Reference ML script is broken + single-batch/random-CV.** `experiments/livedead_ml_experiment.py`
fails on `import preprocess` and uses random KFold. Port into `src/` with the import fixed, **sklearn
`Pipeline` in-fold** (the baseline already uses `make_pipeline` — the leakage-safe pattern), batch-
aware grouping, and a synthetic CI fixture.

**A13. GUI protection is headless-only in CI; push logic out of widgets.** The golden isn't in CI
and needs untracked data. Implement branching logic (cascade resolution, well-status derivation,
color mapping, split-governance/FL-leak enforcement) as **pure Qt-free functions with exhaustive
unit tests** (the `cell_geometry`/`analysis_ingest` pattern); widgets stay thin. **Mutation-check
the FL-leak and batch-grouping guards** (a green split test can certify a leaking split).

---

## B. Phased build order (subsystem decomposition)

**Critical path: 0 → 1 → 3 → 4 → 5.** Phase 2 is a parallel branch off Phase 1. Phase 4 **cannot**
parallelize with Phase 3 (it consumes Phase 3's variable-picker/`ctx`) unless that shared contract
is pulled into Phase 1.

| Phase | Subsystem | Depends on | Key integration points |
|---|---|---|---|
| **0** | **Foundations & prerequisites** | — | A0–A13 |
| **1** | Experiment/plate **data-model spine** (lazy container, `batch_id`, active-well swap) | 0 | `app_state.py`, new `session/experiment.py`, `session_io.py` |
| **2** | Experiment **tab UI** (plate widget, metadata, timeline, color library) | 1 | new mode via `app_shell`/`central_swapper`; `_group_color` → registry |
| **3** | Modular **analysis surface** + stats advisor (variable-picker/`ctx` contract) | 1 | `group_stats_panel.py`, `ask_panel.py`, `analysis_ingest.py` |
| **4** | **ML tab** foundation (classical zoo, split choke-point, registry, **data-sufficiency**) | 0, 1, 3 | new `analysis/ml/*`; `AnalysisPanel.addTab`; `qt_worker`; MLflow |
| **5** | ML **deep models + virtual staining** — *exploratory, gated on a data trigger* | 4, 0 (A8) | `analysis/ml/*`; torch |
| **later** | Cross-plate **Project** level | 1 | `session/experiment.py`, composite key |

**Phase 5 is gated, not scheduled.** Both reviewers flag it as several research projects whose
central validation (cross-batch generalization) cannot run on one batch. Trigger: **≥N cells across
≥3 batches AND the classical zoo has plateaued on honest CV.** Until then Phase 5 is "implement +
within-batch sanity + N-invariance/augmentation tests only; defer HPO and any cross-batch claim."
The **data-sufficiency engine moves into Phase 4** (it's useful on one batch) but must be honest
(A-note below).

---

## C. Phase 0 — Foundations (first detailed sub-plan)

**Goal:** remove every structural blocker (A0–A13) so plate/ML work is safe. TDD, commit per task,
headless tests only.

### Task 0.0 — Land specs + plan on the working branch
- [ ] Ensure `docs/planning-consolidated` holds the three specs + lit review (done: commit 83d5183) and
  **commit this plan** there; all worker sessions execute on this branch so every cited artifact
  resolves. Fix any dangling section references. Commit: `docs(plan): program plan on spec branch`.

### Task 0.1 — Extract `main()` mode-wiring for headroom (A2)
**Files:** Create `src/raman/app/mode_wiring.py`; Modify `napari_explorer.py:392-1218`; Test `test_mode_wiring.py`.
- [ ] **Step 1 — failing test** for `build_mode_menu(mode_names, on_switch)` returning QActions wired to the callback, no napari dependency (headless, `QApplication.instance() or QApplication([])`).
- [ ] **Step 2 — run, expect FAIL** (`ImportError`).
- [ ] **Step 3 — implement** by lifting the QAction/`insertAction`/`ModeStyler`/`triggered.connect`/`register` block (`napari_explorer.py:720-746,1075-1089`) into the module, parameterized; leave a **delegator table** so future tabs add ~1 line.
- [ ] **Step 4 — rewire `main()`**, deleting the lifted lines; extract extra margin for Phases 2/4.
- [ ] **Step 5 — run** fast suite incl. `test_codebase_metrics`, `test_no_dangling_globals`, `test_self_attrs_exist`; PASS with `main()` comfortably < 827.
- [ ] **Step 6 — commit** `feat(app): extract mode-wiring from main() for headroom`.

### Task 0.2 — Session schema v4 migrate-on-read gate (A3)
**Files:** Modify `targeting_common.py:36`, `session_io.py:26-30,447-453`; Test `test_session_io.py`.
- [ ] Failing test: v3 bundle → `migrate_manifest(manifest, from_version)` returns v4-shaped; unknown-future version **raises** (not warns). → FAIL → implement branch (known→migrate, newer→refuse) → round-trip PASS → commit `feat(session): v4 migrate-on-read gate`.

### Task 0.3 — Per-well scratch + session key (A4)
**Files:** Modify `session_io.py:63-85,173-183`; Test `test_session_io.py`.
- [ ] Failing test: two keys keep independent scratch dirs; committing one doesn't delete the other's extracts; distinct session keys. → FAIL → replace the three globals with a per-key registry → PASS (no single-session regression) → commit `fix(session): per-key scratch (multi-session safe)`.

### Task 0.4 — Memory-model spike + benchmark (A0)  *[precedes Phase 1]*
**Files:** Create `src/raman/session/experiment.py` (skeleton: `ExperimentHandle`, `WellHandle`), `scripts/bench_well_rss.py`; Test `test_experiment.py`.
- [ ] Failing test: `WellHandle` exposes metadata + store-ref + obs table **without** materializing `bf_img`; `Experiment.activate(well_id)` materializes exactly one `AppState` and `deactivate` releases it (assert via a fake heavy payload that a weakref is collected).
- [ ] Benchmark: `bench_well_rss.py` loads 1/2/4 wells and prints peak RSS; record numbers in the Phase-1 sub-plan. → implement lazy handle + activate/evict → PASS → commit `feat(session): lazy per-well experiment handles + RSS bench`.

### Task 0.5 — Capture measured point positions at acquisition (A8a)
**Files:** Modify `targeting_export.py`, `pointlist_results.py:236-344` (`MergedResult`, npz I/O); Test `test_pointlist_results.py`.
- [ ] Failing test: the export→merge round-trip carries `point_x/point_y` (measured stage/pixel coords) alongside each spectrum; `read_merged_npz` restores them. → implement a positions sidecar / thread from the export plan (the point name carries only `cell_id`/`sub`) → PASS → commit `feat(targeting): persist measured point positions through the round-trip`.

### Task 0.6 — Persist per-point provenance once, read cached (A8b)
**Files:** Modify `analysis_ingest.py:38+`, `point_provenance.py`; Test `test_analysis_ingest.py`.
- [ ] Failing test: provenance (region/`r_ella`/medial-axis) is computed **once at the ingest event** from **measured** positions and cached on the art; `build_art_from_merged` reads the cache and does **not** recompute per build; region comes from measured (not re-sampled) positions when available; legacy → `provenance_complete=False`. → implement → PASS + a benchmark asserting no per-build provenance cost → commit `feat(analysis): persist per-point provenance at ingest (cached)`.

### Task 0.7 — Spectral-QC gate, thresholds from adjudicated spectra (A9)
**Files:** Create `analysis/spectral_qc.py`; Modify `analysis_ingest.py`; Test `test_spectral_qc.py`.
- [ ] Failing test: `spectral_qc(...)` flags saturation/low-SNR/off-cell with per-spectrum reasons; a clean spectrum passes; a hand-adjudicated fixture set reproduces the expected keep/drop labels. → implement the three checks + wire as an **audited, versioned, reported** gate in `build_art_from_merged` (excluded logged with reasons, config flag default-on) → PASS + **mutation-check** it goes RED on a saturated fixture → commit `feat(analysis): audited spectral-QC gate at ingest`.

### Task 0.8 — `ml` / `ml-export` extras + wheel audit (A10)
**Files:** Modify `pyproject.toml`, `requirements.txt`, `docs/PACKAGING.md`; Test `test_ml_optional_imports.py`.
- [ ] Add `ml = [xgboost, skops, shap, optuna, safetensors]` and `ml-export = [onnx, onnxruntime]`; document CUDA-index order. Attempt cp314 resolution per package; record results. `pytest.importorskip`-guarded import-smoke. → commit `build: opt-in ml + ml-export extras`.

### Task 0.9 — Port reference baseline: grouped CV + Pipeline + MLflow (A1, A12)
**Files:** Create `src/raman/analysis/ml/baseline.py`, `ml/splits.py` (the governed split choke-point); Test with synthetic fixture.
- [ ] Failing test: on synthetic `(spectra, FL-score, batch_id, cell_id)`, the **split choke-point** emits a partition where **no `batch_id` spans train/test**, refuses a "generalization" label when `n_batches==1`, and forbids the target's FL as a feature (FL-leak guard); `run_baseline` uses an in-fold sklearn **`Pipeline`** (preprocess+scaler+model) + a label-permutation control; ρ beats the permuted control. → implement (fix `import preprocess`; grouped split; Pipeline; MLflow local file-store logging of params/metrics/artifacts + a run-fingerprint = data hash + versions + git SHA + determinism flags) → PASS (CI-safe synthetic) → **mutation-check** the FL-leak and batch-grouping guards go RED when violated → commit `feat(ml): baseline with governed batch-aware split + Pipeline + MLflow`.

### Task 0.10 — P0 integrity items (A7)
- [ ] Land the open P0 items (id-keyed FL storage `:191`; remaining library prints `:223`) as small TDD tasks, or scope Phases 1/3/4 off the god-functions until netted. Decide in the Phase-0 sub-plan.

**Phase 0 exit criteria:** specs+plan on branch; `main()` < 827 with margin; v4 migrate-on-read; per-key scratch; lazy well handles + RSS benchmark recorded; measured positions persisted; provenance cached at ingest (region-from-measured); audited spectral-QC (+mutation-verified); `ml`/`ml-export` extras with a recorded cp314 wheel audit; baseline ported with a batch-aware split choke-point + `Pipeline` + MLflow + mutation-verified guards; fast suite + structural guards green on Linux+Windows.

---

## D. Dual-perspective review (2026-07-15)

Two independent adversarial reviewers (senior developer; research-ML/data-scientist vs industry
tooling) read the plan, specs, and codebase. Both verified every Phase-0 structural claim against
the source and confirmed them. Findings below with disposition; ✅ = folded into this revision.

### P0 (both lenses)
1. **[DEV] Memory: 24 resident `AppState`s won't fit in RAM.** ✅ → **A0** (lazy per-well handles,
   materialize active only, RSS benchmark; Task 0.4).
2. **[DS] Batch identity / honest LOBO undefined & unachievable; cell-group ≠ batch-group.** ✅ →
   **A1** (`batch_id`; split choke-point refuses generalization at `n_batches==1`; Task 0.9).
3. **[BOTH] Specs/plan not reliably on the execution branch.** ✅ → **Task 0.0** (execute on
   `docs/planning-consolidated`; commit the plan there).

### P1
4. **[DEV] Swap latency rebuilds the startup bottleneck.** ✅ → **A6** (view-state cache, qt_worker,
   <500 ms warm-swap acceptance criterion).
5. **[DEV] Sequencing: Phase 4 depends on Phase 3.** ✅ → **§B** critical path 1→3→4→5, 2 parallel.
6. **[BOTH] Deep models are a trap on single-batch data.** ✅ → **§B** Phase 5 gated on a data
   trigger; classical zoo (Phase 4) is the deliverable; data-sufficiency pulled into Phase 4.
7. **[BOTH] ONNX shouldn't be a hard `ml` dep (cp314 wheels lag; export-only).** ✅ → **A10** split
   `ml`/`ml-export`, lazy imports, wheel audit.
8. **[DEV+DS] Provenance recomputed on a path rejected as too slow; measured-position capture is the
   real hard part.** ✅ → **A8**, Tasks 0.5 (measured positions, first-class) + 0.6 (persist-once,
   cached).
9. **[DS] Data-sufficiency extrapolation is dishonest at single-batch (under-projects needs).**
   ✅ (partial) → §B note: the Phase-4 engine restricts to **interpolation within the observed
   n-range with wide bootstrap bands**, plots empirical points (no asymptote extrapolation), and
   annotates "assumes new cells exchangeable with this batch." *Requires an ML-spec §9 edit.*
10. **[DS] SSL pretraining is a leakage vector.** ✅ (Phase-5 rule) → pretraining/feature-selection/
    HPO/scaler/SSL all consume the **same** partition from the split choke-point; SSL only on the
    train fold; add a test asserting no test-fold index reaches any pretraining step. *Requires an
    ML-spec §6.3/§13 edit.*
11. **[DS] Virtual-staining needs calibration + applicability-domain + per-cell conformal
    intervals.** ✅ (Phase-4/5 requirement) → add conformal prediction, an OOD/abstain check, and a
    reliability curve before any "virtual stain" ships. *Requires an ML-spec §11 edit.*
12. **[DS] Stain-artifact auto-crop loop risks circular/overfit selection — and may be unnecessary
    for the primary stain.** ✅ → freeze the crop mask a-priori **or** derive in-fold and prove band
    stability across folds/≥2 batches; **first confirm empirically that a 532 nm/Fixable-Blue Raman
    artifact even exists** (memory: Fixable Blue is UV-excited, spectrally separate). *Requires an
    ML-spec §10 edit.*
13. **[DS] Reproducibility: adopt MLflow local + mandate sklearn `Pipeline`; keep the split
    choke-point bespoke; add a run-fingerprint.** ✅ → Tasks 0.9; tech-stack + A12.
14. **[DS] Spectral-QC thresholds unspecified/unvalidated.** ✅ → **A9** adjudicated thresholds,
    audited/versioned QC.

### P2
15. **[DEV] A5 widget-serialization also covers Explore/Results state; add a dirty-swap guard.** ✅ → **A5**.
16. **[DEV] main() gate is one-shot; budget for later tabs.** ✅ → **A2** extract margin + delegator table.
17. **[DEV] Push branching logic Qt-free; mutation-check FL-leak & grouping guards.** ✅ → **A13**.
18. **[DS] Nested HPO buys mostly variance at this scale.** ✅ → small fixed grids for the classical
    zoo; Optuna/pruning reserved for the deep phase; emit HPO stability as a diagnostic. *ML-spec §8 note.*
19. **[DS] Run-fingerprint (data hash + versions + git SHA + determinism flags).** ✅ → Task 0.9.

### Follow-up spec edits — APPLIED (2026-07-15)
Findings 9, 10, 11, 12, 18 are folded into the **ML-tab spec**: SSL leakage guard (§6.3, §13),
HPO-variance diagnostic + fixed grids for the classical zoo (§8), data-sufficiency single-batch
honesty — interpolate, don't extrapolate an asymptote (§9), stain-artifact loop guardrails +
"confirm the 532 nm/Fixable-Blue artifact exists first" (§10), and virtual-staining **calibration +
applicability-domain/abstain + conformal per-cell intervals** (§11). Findings 1 (lazy container) and
2 (batch_id / honest-LOBO) are in the **plate spec** §3.1/§6 and **ML spec** §7.

---

## Self-review notes
- **Spec coverage:** plate spec §3–9 → Phases 1–3; ML spec §2–13 → Phases 4–5 (validity caveats via
  §D 9–12); per-point provenance §14.1 → Tasks 0.5–0.6; export §12.1 → Phase 4.
- **Scope:** a program plan; each phase gets its own bite-sized plan when built.
- **Known deferrals:** the ML-spec validity edits (§D follow-ups); zarr-vs-plate final sequencing (A11).

---

## Gap-fix addenda (2026-07-15, from the completeness audit)

Concrete tasks/invariants folding in `planning-gaps-and-decisions.md`. Placement + gap#/decision noted.

- **[gap 2] Phase-1 prerequisite — A6 AppState persistence boundary:** build
  `AppState.to_persisted()/from_persisted()` + a typed `PERSISTED_KEYS` **before any active-well
  swap**. Reconcile A5 (swap-time serialization) and A6 (save-time boundary) into **one**
  `PERSISTED_KEYS` contract shared by swap and save; guard with a key-set-equality test on the
  **REAL** `AppState` (routed fields like `um_per_px` can only be set to `None`, not popped — a
  plain-dict stand-in misses it).
- **[D1] Phase-0/analysis — canonical spectrum unification (before Task 0.9 trains):** unify the
  three per-cell aggregations to **`mean(preprocess(points))`**; add a test asserting
  `art['spectra']`, the nuc/cyto paired-test per-cell vector, and the ML pooled vector use the
  **same** operator; record the aggregation operator in the ML run manifest; run `preprocess(mean)`
  as a sensitivity check. (Affects published numbers.)
- **[D2] Plate Phase-1 — batch_id capture:** `batch_id` is a **required, prompted** field tied to the
  Seed/prep event; non-dismissible warning when wells span multiple acquisition days but share a
  `batch_id` (or vice versa); the split choke-point logs the batch map in every run manifest. Add a
  **batch_id-assignment task**, not just the column.
- **[gap 23] Task 0.9 extension — split invariant:** assert the ML-spec §13 invariant for **every**
  classical-baseline fitting step (scaler + any in-fold feature selection), mutation-checking that a
  deliberately leaking feature-selection step goes RED (not only batch-grouping + FL-leak).
- **[gap 17] Task 0.5 refinement — measured positions:** first a Phase-0 **investigation** — does the
  WITec spectral export report measured per-point XY at all? If only *requested* positions exist,
  set `provenance_complete=False` and gate region/`r_ella` features out of headline results; the
  positions sidecar is keyed `(kind, cell_id, sub_point)` (identical to `point_spectra`), survives
  `merge_band_results` dedup, and records a requested-vs-measured discrepancy.
- **[gap 14] Task 0.4 — RSS acceptance threshold:** state a concrete peak-RSS budget on Herb's
  reference machine (active well + neighbours < X GB; per-handle overhead < Y MB so 24 wells fit)
  and make Task 0.4's exit **conditional on meeting it** (parity with A6's `<500 ms` swap bound).
- **[gap 24] Task 0.7 — non-circular QC:** split adjudicated spectra into a **threshold-setting** set
  and a **held-out** validation set; acceptance = reproduces labels on the *held-out* set at ≥ X.
- **[gap 16] Cross-phase owner table + pull-forwards:** add a "created-by / consumed-by" table for
  cross-cutting objects; **pull the minimal ctx/variable-picker contract and the color-registry data
  structure into Phase 1** so Phases 3/4 don't depend on later-phase artifacts (resolves the
  acknowledged 3→4 coupling instead of leaving it a note).
- **[gap 18] Legacy → Experiment import task:** `.zip` → `AppState` → adopt a v1 `.rmz` well store
  (with the stamped composite key) → register as the sole `WellHandle` of a 1-well `Experiment`;
  test a real legacy session round-trips into the container and back with **art identity**.
- **[gap 21] Unstained-control design check:** the Experiment tab **warns** when a plate has no
  unstained-control well-group (and, if a stain-artifact analysis is intended, no paired
  stained/unstained wells of the same condition) — an experimental-design constraint surfaced
  **before acquisition** (can't be retrofitted).
- **[gap 20] Unify the replication doctrine:** the stats advisor applies the same batch-awareness as
  the ML surface — when compared wells share one `batch_id`, warn a "population/generalizable" claim
  is single-batch (offer a within-batch descriptive framing), mirroring the ML `n_batches==1`
  refusal. One replication-unit doctrine across Group-Stats and ML.
- **[gap 19] 7 data-model prerequisites (decision):** schedule the load-bearing ones — a **single
  canonical provenance/staleness signature** (unify the two `built_from` schemes), id-keyed obs
  enforcement, one `Cell` construct — **before the default flip (zarr Z6)**, or record the deferral
  risk explicitly. Don't let "faithful 1:1 port" silently override "land these before freezing."
- **[D4] Coordination:** retire the overlapping `ARCH_BACKLOG` C2/A6 Ralph tracks; reconcile its
  stale state (`main()`=827, not 1091); point the loop at these reviewed plans.
- **Deferred to Herb (register):** the multi-week incremental-acquisition durability call (per-well
  sealing vs directory autosave — gap 22) and the exact 2nd/3rd-batch acquisition roadmap (decision 3).
