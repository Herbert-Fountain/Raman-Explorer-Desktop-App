# Experiment/Plate + ML Tab — Program Implementation Plan

> **AMENDED (2026-07-19, then 2026-07-20) — read the newest layer first.** The "current reality" this plan
> assumes is revised by `docs/superpowers/specs/2026-07-19-ml-plan-revision-and-chemical-priors.md` (Part I
> deltas — e.g. Optimal Sensor Placement delivered a prerequisite, and "no supervised ML in the app" needs a
> qualifier) and then by the **Herb-accepted** `docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md`,
> which is now the **canonical top layer**. The 2026-07-20 layer re-baselines three things this plan states as
> fact: **A2** (`main()` is now **793** = the gate, **zero** headroom, not 827); **A1** (a batch/replicate
> concept **does** exist now — `round_id`/`AcquisitionSession` — so `batch_id` is a *reconciliation*, not a
> greenfield build); and the **"zarr first"** sequencing (the data-model spine is now decoupled from the
> unwired zarr transition). Read the 2026-07-20 layer before executing anything here.

> **For agentic workers:** This is a **program plan** — a prioritized pre-development
> challenge list plus a phased decomposition into subsystem sub-plans. Each phase becomes its
> own detailed, bite-sized plan (via superpowers:writing-plans) when next to be built. Phase 0
> is detailed here because it gates everything. The companion specs and this plan all live on
> **`main`** now (the old `docs/planning-consolidated` consolidation branch no longer exists);
> execute the work on a fresh branch off current `main`. Steps use checkbox (`- [ ]`) syntax.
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

**Companion specs** (all on `main` now; the old `docs/planning-consolidated` branch is gone — see
`planning-gaps-and-decisions.md` gap #1. Cited line numbers may have drifted as `main` advanced;
re-derive them against the current files before relying on them):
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

**A1. ★ No batch identity → "honest LOBO" is undefined and currently unachievable.**
> **[2026-07-20 correction]** This is no longer true: a batch/replicate axis **does** exist —
> `round_id` (per-cell obs), backed by `AcquisitionSession(session_id, operator-confirmed `acq_date`,
> machine_stamp)` in `core/acquisition_session.py`, threaded through the `analysis_ingest` choke-point.
> So `batch_id` is a **reconciliation** with `round_id`/`acq_date` (see the 2026-07-20 layer, Part III),
> **not** a from-scratch column. The rest of A1 (random cell-level CV in the reference baseline) still holds.
There was no
`batch`/`replicate` concept anywhere in `src/` *when this was written*; the data is single-batch; the reference baseline
uses random cell-level `StratifiedKFold` (`livedead_ml_experiment.py:134`). "Grouped CV" conflates
*cell*-grouping (a multiple-instance leakage control) with *batch*-grouping (a generalization
estimate) — they are different guarantees.
*Resolution:* add an explicit **`batch_id`** to the data model (distinct from well/experiment — a
batch = one prep/day/operator run). The governed split choke-point selects the **coarsest available
grouping** and **refuses to emit a "generalization" metric when `n_batches == 1`**, labelling it
loudly *within-batch / optimistic*. Separate the two grouping concerns in code and docs. Cross-batch
claims are deferred until ≥2–3 batches exist.

**A2. `main()` has zero headroom against the function-length gate.** `napari_explorer.py:main`
= exactly **793** = `MAX_FN_LINES` (`test_codebase_metrics.py:17`; the gate was ratcheted **827→793** on
2026-07-19, shape-clustering Phase 0a — so this remains a hard zero-headroom blocker at the new number).
Any net line fails CI; a new mode needs ~15–20.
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

### Task 0.0 — Land specs + plan on the working branch — ✅ effectively DONE
- [x] The three specs + lit review and this plan all live on **`main`** now (the consolidation onto a
  single branch happened, and that branch was later folded into `main` — `docs/planning-consolidated`
  no longer exists). Every cited artifact resolves from `main`. A worker starts from a fresh branch
  off current `main`; only re-derive any drifted section/line references before relying on them.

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
3. **[BOTH] Specs/plan not reliably on the execution branch.** ✅ → **Task 0.0** (now resolved: all
   specs + this plan live on `main`; execute on a fresh branch off `main`).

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

---

## E. Second-round reviews & the masked-input contract (2026-07-15)

Three further review rounds after §D — a **two-lens ML review** (workflow `wzv4i6b31`, 28 verified
findings: 14 developer / 14 data-scientist), a focused **crop-strategy review** (`w4pr77plx`, 29
verified), and the **masked-input / stain-artifact contract now spec'd at ML-spec §10.1** (commit
`53ae699`). New pre-dev challenges **A14–A19**, Phase-0 task deltas, and detailed Phase-4/5 tasks
below. ✅ = folded here. Cross-cutting theme both lenses hit: *the canonical grid + crop machinery
must live **inside** the leakage-safe split choke-point, not beside it.*

### E.1 New pre-development challenges

**A14. ★ Cross-batch canonical wavenumber grid — resample-or-refuse (P0 for LOBO).** `merge_band_results`
asserts a shared axis **only within one merge** and never resamples (`pointlist_results.py:69,103`);
across batches (WITec grating repositioning + per-session `crop_range`) axes differ, and the
cross-batch **assembly stacks them with no axis check** → *silent column misalignment* (same length,
different wavenumbers → wrong predictions, no crash). A boolean crop "over the canonical grid" is
undefined when batches don't share a grid. **Resolution:** the ML-dataset assembly / split choke-point
resamples every batch onto a fixed **project target grid** (documented interp + edge handling),
records per-batch axis provenance + max resampling residual in the manifest, and **refuses** to pool
batches whose native axes exceed a drift tolerance. Cannot fire at `n_batches==1`; design into the
choke-point now (Task 0.9 delta). *(dev-A2 / ds-A2, ds-A4-data — CONFIRMED P1.)*

**A15. The D1 aggregation flip must be A/B-tested on real data before it is frozen (not assumed).**
`preprocess(mean)` → `mean(preprocess)` do **not** commute (arPLS + L2 are nonlinear), and per-point
arPLS on ~2.6 low-SNR points can *degrade* the target; the published **ρ≈0.42 was measured under
`preprocess(mean)`**, and the flip can also shift the Group-Stats significance masks. **Resolution:**
strengthen gap-fix **D1** — *run the A/B on the real Huh7 session first* (reuse the float32-proof
harness), keep whichever operator wins for the cell-level vector, **record the operator per artifact**
in the manifest, report it as a methods decision. Do this **before Task 0.9 trains anything.**
*(ds-A1 — CONFIRMED P1.)*

**A16. A mask-aware `MLDataset.assemble` choke-point + a `CropAdapter` protocol.** Make "wrong mask at
inference" structurally impossible the way `analysis_ingest.validate_or_raise` makes "wrong labels"
impossible. `MLDataset.assemble(art, canonical_grid, mask, split) → folds` with `validate_or_raise`:
`len(mask)==len(grid)`; the mask applied **identically to train and test** *and* to both `spectra` and
`point_spectra` (pins the operator order, A-note below); SSL / scaler / HPO / feature-selection / crop
all draw the **same** partition. `CropAdapter` = a 3-function protocol (`ClassicalDropAdapter` =
`spectrum[mask]`; `CNNPartialConvAdapter`; `TokenDropAdapter`) — ship **only the classical adapter in
Phase 4**, stub the deep two as `NotImplementedError`. *(dev-B2 / B3 / A1 — CONFIRMED P1/P2.)*

**A17. One shared synthetic ML fixture, built FIRST (highest-leverage ease-of-execution item).**
`analysis/ml/synth.py::make_synthetic_dataset(n_cells, n_points, n_wn, n_batches, seed)` with three
**known** injected features: a signal band the target depends on, an additive per-batch offset, and a
"stain-artifact" band present only in stained replicates (tiny by default, <5 s; scale-up knob for the
slow suite). Every hard test becomes a property test (split → no batch spans folds; SHAP peaks at the
injected band; **partial-conv → injected band survives a crop of the artifact band**; sufficiency →
error ↓ with n; artifact gate → flags the artifact band, not the signal band). Phase-0 prerequisite,
**before Task 0.9.** *(dev-B1 — CONFIRMED P2; de-risks A14/A16/§10.1.)*

**A18. Test taxonomy + lazy ML imports (CI hygiene, before any ML test lands).** The repo has **zero**
pytest markers; `testpaths=["src"]` auto-collects any `analysis/ml/test_*.py` into the single 120 s
CPU fast job whose comment assumes "the fast suite never loads torch." **Resolution:** define
`slow`/`ml`/`gpu` markers, `addopts = -m "not slow"`, a separate opt-in/nightly slow job, and a guard
test that an unmarked slow test fails; require `analysis/ml/*` + `build_ml_widget` to import
torch/xgboost/mlflow/skops/shap/optuna **inside functions**, plus a **negative smoke test**
(`import raman.app.napari_explorer` pulls in neither `torch` nor `mlflow`). *(dev-A3 / A4 — CONFIRMED P2.)*

**A19. Persist RAW spectra + make preprocessing an in-fold Pipeline stage keyed by the mask.** Today
only preprocessed float32 is stored (`analysis_ingest.py:105,140`); the typed art carries no raw. The
§10.1 honest-crop recipe **requires** raw: retain raw per-cell + per-point in the `RamanDataset`
contract, and wrap `RamanPreprocessor` as an **in-fold sklearn Pipeline stage parameterized by the
mask**, so baseline/normalize recompute on the masked axis (contiguous arPLS + down-weight → crop →
L2-on-retained). Per-spectrum preprocessing learns no cross-cell parameters, so moving it in-fold
stays leakage-safe. *(ds-B3 / ds-data-1 — CONFIRMED P2; enables §10.1.)*

### E.2 Phase-0 task deltas

- **Task 0.11 (new) — synthetic ML fixture (A17)**, landed **before Task 0.9**; every later ML test
  builds on it.
- **Task 0.9 extensions (the split choke-point grows):** (a) **cross-batch grid resample-or-refuse**
  (A14) with a unit test that two synthetic batches on offset axes pool onto the canonical grid or
  refuse; (b) **mask-aware `assemble` + `validate_or_raise`** (A16); (c) the **in-fold crop-mask is a
  first-class choke-point output**, derived from train-only stained/unstained cells, with a
  mutation-test that a deliberately test-leaking mask derivation goes RED (beyond gap-23's generic
  feature-selection leak check); (d) **run the D1 A/B (A15)** and record the winning operator before
  any baseline metric is reported.
- **Task 0.8 extension — marker taxonomy + lazy imports + negative smoke test (A18).**
- **Task 0.6 / ingest extension — persist RAW per-cell + per-point (A19)** as part of the
  `RamanDataset` contract (so the in-fold preprocessing Pipeline has raw to work from).
- **Exit-criteria addenda:** synthetic fixture landed; split choke-point does cross-batch
  resample-or-refuse + mask-aware assemble + in-fold-mask leak guard (all mutation-verified); D1 A/B
  run + operator recorded; raw spectra persisted; marker taxonomy + lazy-import negative smoke test green.

### E.3 Phase-4 — masked-input contract & honest crop (implements ML-spec §10.1)

Task-level (each gets bite-sized TDD when built; all on the A17 synthetic fixture):

- **4.M1 — the two-test gate (standard, per stain).** Per-wavenumber permutation-**FDR** detection +
  per-wavenumber **equivalence** (TOST / the existing bootstrap Δ-CI, `group_stats.ci_lo/ci_hi`) with
  pre-registered **Δ = 0.2 × per-wavenumber biological SD**, over the whole spectrum → the 4-state
  verdict map. TDD: a planted artifact band is flagged *and* not-equivalent; a clean band is
  certified equivalent; an underpowered fixture returns "inconclusive," never "clean."
- **4.M2 — the fitted preprocessor+mask object.** Contiguous arPLS + **down-weight the flagged band**
  (not per-segment) → crop → **L2 on retained columns**; masks stored as **cm⁻¹ intervals + a
  fingerprint**; `predict()` **refuses on axis mismatch**; `ClassicalDropAdapter` only (deep adapters
  stubbed). Mutation test: applying the mask *after* preprocessing changes retained-column values
  (proves order matters); a save→reload round-trip reproduces to per-model tolerance.
- **4.M3 — same-batch paired unstained control + within-batch (block-restricted) permutation** for the
  artifact test (extends gap-21's design check to "paired same-batch"); report a well-swapped negative
  control. *(ds-A5.)*
- **4.M4 — nested-crop honesty:** crop decided on **inner** folds, applied to an **outer** fold that
  never informed selection; a **random-band negative control** (crop equal-width bands outside the
  flagged set → metric must move *less*); crop-selection provenance (which fold selected vs reported,
  iteration count, rule) in the manifest. *(ds-A4 / B2.)*
- **4.M5 — confound residualization (co-reported sensitivity arm):** project onto the orthogonal
  complement of the in-fold train-only stained−unstained subspace; report **Raman-only vs cropped vs
  residualized** LOBO deltas; material disagreement ⇒ diffuse artifact ⇒ escalate. **Gated ≥2 batches.**
- **4.M6 — data-sufficiency honesty:** **bound/disable the points-per-cell sweep** at the ~2.6-point
  range (no misleading "plateaued" over 3 points); **mutation-test the single-batch honesty guard**
  (engine refuses a fitted asymptote when `n_batches==1`). *(ds-B4; strengthens §D-9.)*
- **4.M7 — ops & reproducibility:** virtual-staining fan-out **off the UI thread** via `qt_worker`
  (cache loaded packages by `(stain,version)`) + predicted-score columns **routed back through the
  choke-point** for id/length validation *(dev-A5)*; **atomic** model-package write (`os.replace` +
  checksum the reload guard verifies) + Optuna **persistent** study + MLflow run finalization + a
  resume-or-discard prompt *(dev-A6)*; **LOBO refit-on-all** registered artifact (folds → honest metric;
  one model refit on all in-scope cells, stamped with its LOBO score) + fold-blob retention behind a
  debug flag + gitignored `runs/` *(dev-B6)*; **two-contract TDD** — bit-identical seeded metrics for
  the classical path, invariant tests (permutation-control → chance; injected-signal recovery;
  N-invariance) within-tolerance for torch *(dev-B4)*; **run-fingerprint hashes mask + canonical grid +
  preprocessor config**, not just data + seeds *(dev-B5)*.
- **4.M8 — trust honesty:** pre-register the crop **concentration trigger** (or always report
  cropped-vs-uncropped); calibrate the **OOD/novelty check on *unstained* cells**; state explicitly
  that deployment-distribution calibration is unobtainable (unstained cells lack FL labels). *(ds-A6.)*
- **4.M9 — SSL enable-gate + manifest honesty ledger:** an explicit numeric gate on SSL (min
  points/cell for disjoint contrastive views, min total spectra) before the lever is enabled *(ds-A7)*;
  the manifest records axis provenance + resampling residual, aggregation operator, crop-selection
  provenance, artifact test type + equivalence result, SSL gate values — so any published number is
  reconstructable and any leakage vector auditable *(ds-B5)*.

### E.4 Phase-5 (gated, deep) additions

- **Partial-conv CNN adapter** with **per-layer valid-mask re-injection** (or bounded receptive field)
  so an interior gap doesn't silently "heal," + a deterministic CPU golden-value test that a masked
  column ≡ deleted-then-refilled in the conv numerator. *(dev-A8 — only when the CNN arm is built.)*
- **Stain-adversarial gradient-reversal head** on the shared trunk (learn a stain-*invariant*
  representation, no wavenumbers deleted) — the conceptually best de-biasing tool, **deferred to
  ≥2–3 batches**; design the trunk so the head attaches without re-architecting. *(crop-strategy Q2.)*

### E.5 Findings disposition (both recent reviews + crop-strategy)

| Cluster | Finding IDs | Resolution / location |
|---|---|---|
| Cross-batch canonical grid | dev-A2, ds-A2/data-4 | **A14** + Task 0.9(a) |
| D1 aggregation A/B before freezing | ds-A1 | **A15** (strengthens gap-fix D1); pre-0.9 |
| Mask-aware choke-point + CropAdapter | dev-B2/B3/A1 | **A16** + Task 0.9(b), 4.M2 |
| Synthetic fixture first | dev-B1 | **A17** = Task 0.11 |
| Test taxonomy + lazy imports | dev-A3/A4 | **A18** + Task 0.8 delta |
| Persist raw + in-fold preprocessing | ds-B3/data-1 | **A19** + Task 0.6 delta, 4.M2 |
| Crop decision in-fold, upfront, permutation-only; SHAP verify-only | crop-Q1, ds-A3/A4 | ML-spec §10.1(2); 4.M1/4.M4 + Task 0.9(c) |
| Inference order (mask on raw axis, one fitted object) | crop-Q3, dev-A1 | ML-spec §10.1(3-4); 4.M2 |
| Cropping vs alternatives (crop default; residualization; adversarial deferred) | crop-Q2 | ML-spec §10.1(5); 4.M5, Phase-5 |
| Two-test gate + equivalence + Δ + verdict map | ds-B1, "check-don't-assume" | ML-spec §10.1(1); 4.M1 |
| Paired same-batch unstained control + block permutation | ds-A5 | 4.M3 (extends gap-21) |
| Nested-crop honesty + random-band control | ds-A4/B2 | 4.M4 |
| Points/cell sweep bound + single-batch guard test | ds-B4 | 4.M6 |
| Fan-out off-thread; atomic package; LOBO refit-on-all; two-contract TDD; fingerprint | dev-A5/A6/B4/B5/B6 | 4.M7 |
| Trigger pre-registration + OOD-on-unstained | ds-A6 | 4.M8 |
| SSL enable-gate; manifest honesty ledger | ds-A7, ds-B5 | 4.M9 |
| Partial-conv mask-propagation; adversarial GRL | dev-A8, crop-Q2 | Phase-5 (E.4) |
| Refuse-on-axis-mismatch reload guard | dev-A7 | ML-spec §10.1(4); 4.M2 |

**Net for what ships now (single batch, tree zoo, likely-empty mask):** the effort is the **gate +
the split/preprocessing plumbing** (A14–A19, Task 0.9 deltas, 4.M1–4.M2), *not* the crop loop —
most of 4.M3–4.M9 and all of Phase-5 are gated on ≥2 batches or a confirmed artifact.
