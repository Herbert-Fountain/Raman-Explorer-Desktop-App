# Raman Cell Explorer — Refactoring & Scaling Roadmap

> **Status: living document.** Picked up and put down across many sessions. The checkboxes are
> the source of truth. Do not mark a box `[x]` until `pytest src` is green and the change is
> committed. See **How to use this document** below.
>
> Created 2026-07-07. Grounded in a six-agent architectural audit + two adversarial perspective
> re-maps (skeptical developer; big-data/analysis-systems) + confirmed industry standards
> (sources in the appendix). Evidence lives in `src/raman/app/napari_explorer.py` and the sibling modules.
>
> **⤷ See also `docs/CODEBASE_HEALTH.md`** (2026-07-09) — the post-refactor health audit + the
> actionable P0–P3 checklist. Headline: the E-series seams are real, but the god-file was *relocated*
> into three god-methods, not eliminated; do **P0** (enforce `validate()` + adopt logging) before new
> features on the spectra/gating/segmentation/ingest paths.

---

## 0. Why this document exists

The app works and its science-bearing logic is well tested — but ~60% of the code (**15,927
lines**) sits in a single function, `napari_explorer.py::main()` (starts line 191), containing
**~503 nested functions + 14 nested classes** that share an **untyped `_state` dict** (~724
references, no schema) and three bridge dicts. This is the dominant maintainability risk: it is
hard to navigate, nearly impossible to unit-test, and every edit carries silent-breakage risk
(287 bare `except` clauses swallow errors; there is no `logging`, only 103 `print`s).

This roadmap fixes that **safely and incrementally** — never a big-bang rewrite — while setting
up the data model for the project's real future: **ML on Raman spectra and much larger,
multi-batch datasets.** It is sequenced so the app stays fully working and fully tested after
every milestone.

**Two hard constraints, always:**
1. **Behaviour-preserving.** A refactor must not change any scientific result. We pin behaviour
   with characterization (golden-master) tests *before* moving code.
2. **Always green.** Every milestone ends with `pytest src` passing (the 10 headless-OpenGL dock
   skips are expected) and a commit.

---

## How to use this document (multi-session, resumable)

- **Checkboxes are the source of truth.** `- [ ]` not started · `- [~]` in progress (add a note)
  · `- [x]` done **and** verified (tests green + committed). Never `[x]` until both hold.
- **Phases are dependency-ordered; work top-to-bottom within a phase.** Each milestone lists its
  dependencies — do not start one whose dependencies are unchecked.
- **One milestone = one or a few commits, always green.** If a milestone is too big for one
  sitting, split it in place with sub-checkboxes.
- **Before executing a milestone, write a detailed sub-plan** with the `superpowers:writing-plans`
  skill into `docs/superpowers/plans/YYYY-MM-DD-<milestone>.md`. *This* document gives the WHAT,
  WHY, dependencies, and acceptance criteria; the sub-plan gives the bite-sized HOW for that one
  milestone. (Writing exhaustive step-code for milestone E16 today would be premature — the code
  will have moved by the time we reach it.)
- **Resume protocol for a fresh session:**
  1. Read this file top-to-bottom.
  2. `pytest src -q` → confirm a green baseline (expect `... passed, 10 skipped`).
  3. Find the first unchecked milestone whose dependencies are all `[x]`.
  4. Write/open its sub-plan; execute it (characterization test first).
  5. Tick the box; append a one-line entry to the **Progress log** at the bottom.

---

## 1. Guiding principles (the method — non-negotiable)

From established practice (sources in the appendix). These are the safety rails.

1. **Strangler Fig, never big-bang.** Carve one cohesive region out of the monolith at a time,
   behind a stable seam; keep old + new coexisting until the new is proven; then delete the old.
   The app stays working after every step. We **shrink** `napari_explorer.py`; we never rewrite it.
2. **Characterization tests FIRST.** Before touching a region, pin its *current* behaviour with a
   golden-master test. Extract SECOND. If it can't be tested, make a seam so it can, then test,
   then move. A refactor is "safe" only once the target is covered.
3. **Always green + commit per milestone** (notebook entry when the change is scientific).
4. **Separate decisions from Qt (presenter split).** Business logic moves into pure functions /
   classes holding **no Qt reference**, operating on a typed state slice → unit-testable without a
   viewer. The View becomes thin signal/slot wiring. This is already the house idiom
   (`layer_display.py`); we formalize it.
5. **Push pure logic down — keep doing what works.** ~35 sibling modules are already pure + tested.
   Every extraction continues this: logic → tested module, Qt → thin view.
6. **Type the state.** Replace the string-keyed `_state` dict with dataclasses at the core and
   validated loading at the session/config edge. Migrate incrementally behind a dict-view shim so
   both forms coexist during the transition.
7. **Model analysis data as observations × features (AnnData-shaped).** One decision fixes three
   problems: dict sprawl, out-of-core scaling, and the ML feature matrix. Design for it now.
8. **Reproducibility is a feature.** Seed every stochastic step; keep preprocessing inside ML
   cross-validation folds; record run manifests linking results → exact inputs + params.
9. **Reversibility.** Small commits; a branch/worktree per risky milestone; never delete data;
   keep the legacy path until the replacement is verified.

---

## 2. Current architecture (the map)

**`main()` is not one flat closure** — it is four co-equal window-builder mega-functions (siblings
at indent-4), a legacy napari-canvas explorer (largely superseded), and a mode-switch shell, wired
by three bridge dicts.

**The four window builders** (direct children of `main()`):

| Builder | Line | Role | Owns |
|---|---|---|---|
| `_make_analysis_panel` | 5057 | Analysis tabs (PCA/UMAP/tSNE/Clustering/Heatmap/Group Stats/Ask/Help) | — |
| `_open_targeting_setup_window` | 5432 | Targeting Setup | **`_state`** (init @5451, published @5477) |
| `_open_explore_window` | 13225 | Explore (BF + scatter + FL-gate) | **`art`**, publishes `_explore_ops` |
| `_open_results_window` | 15339 | Results (reuses Analysis via `ctx`) | — |

**Bridges:** `_targeting_shared` (@5338; `["state"] = _state` @5477 — the *same object*, read live by
Explore/Results and occasionally written back); `_explore_ops` (@5340, op registry); `art` (@13708,
rebuilt from `_state["band_results"]`).

**Key anchors:** click hub `_on_plot_mouse_clicked` @9262 · session `_write_session_zip`/`_read_session`/
`_apply_session` @10443–11712 (`_apply_session` @11241 is 420 lines touching every panel) ·
`_build_from_band_results` @14930 · `_build_busy`/`sync=True` spin-wait @14893–15109 · `_um_to_xy`
@10255 **and duplicated @10388**.

**24-region map** (line ranges for orientation; full detail in the audit): Regions 0–2 bootstrap +
napari viewer (GL gate @305); 3–8 **legacy napari-canvas explorer** (~510–2598, likely dead vs the
current flow — verify then delete); 9–11 Analysis (embedding cache @2599 is the best-factored region;
tab builders @3245); 12 mode-switch shell + bridge decls; 13–22 Targeting Setup (scaffold, bands,
fit, FL, landmarks/click hub, mosaic segmentation, **session I/O**, overlays/display-layers, manual
editing); 23 Explore + `art` build; 24 Results + top-level mode switches.

### 2.1 What is already GOOD (keep-doing — do NOT re-solve)

- **The hard part is already done: pure logic lives in ~35 tested sibling modules.** This refactor
  is a **Qt-decomposition problem, not an algorithm-extraction problem.** What's trapped in the
  closure is widget construction, event wiring, and state orchestration — not numerics.
- **Exemplar pattern already in-repo:** `layer_display.py` = pure model → `sanitize()`/validate →
  `to_json`/`from_json`, zero Qt; `test_layer_display.py` drives it viewer-free. **This is the
  template for every extraction.**
- Display-side **gigapixel handling is solved** (overview downsampling, LOD, overview-resolution
  overlays; coverage is *vector* via `cell_fill.py`, not raster).
- **Tiled, VRAM-aware, streaming mosaic segmentation exists** (`segment_mosaic.py`) — just not wired
  into the interactive setup path.
- **Gigapixel stitch is memmap-based** (~one-tile peak RAM, `stitch_montage.py`).
- **Session save is incremental, hash-gated, atomic, verify-before-commit** (`session_incremental.py`).
- **Picklable preprocessor** (`preprocess.py`, `joblib.dump`) — the model-persistence precedent.
- `float32` downcasts already applied; clean import DAG, no cycles.

---

## 3. Perspective feedback

Two adversarial re-maps of the same code, to surface what a neutral audit understates. *(Filled from
the perspectives audit — see Progress log.)*

### 3.1 Skeptical senior developer — risks & de-risking

The critical read. Of 38 test files only 2 import `napari_explorer`, and the one exercising
`main()` checks widget structure, not analysis behaviour → **~15,700 lines are behaviourally
uncharacterized.** `_state` declares 7 keys but ~80+ are written lazily; 287 `except Exception`
(116 are `except: pass`); 275 `.get(...)` fallbacks. The dominant risk mode is **silent wrong
results, not crashes** — for a packaged scientific GUI that is worse than a crash.

**The strongest argument *against* the naive plan (honest pushback — heeded in the sequencing):**
"Extract the closure into presenters" is where this refactor is most likely to *cause*
regressions. The closure's ~500 functions share outer locals by free-variable capture, and only
**two** `nonlocal` sites (@2158–2159, in `_do_resegment`) rebind the core arrays — a weak-but-real
invariant ("exactly two places swap the arrays"). Extracting functions and passing state
explicitly **multiplies** the holders of those arrays; each becomes a staleness bug after a
re-segment, and the current structural-only test net **cannot catch it.** ⟹ **Therefore this
roadmap gates all class-extraction on (a) characterization tests and (b) typed state introduced as
a shim — never naive function-lifting first.**

**P1 — landmines that bite *during* the refactor (all folded into the phase plan):**
- **`_do_resegment` `nonlocal` cluster (@2158–2159)** rebinds 6 core locals (max_label, scatter
  arrays, id maps). Introduce a single `SegmentationResult` object and pass *it* before extracting
  anything downstream, so staleness becomes a type-visible mutation. Characterize load→resegment→
  assert scatter/gate/group consistency first. *(→ handled in E11/E13 sequencing + Phase-0 test.)*
- **Boolean busy-guards live in mutable `_state`, cleared only in the success callback** (`_bf_loading`
  @9066/9072, `_fl_loading`, `_nuc_seg_running`, `_saving`, `_restoring`). A worker that dies before
  `emit`, or a GC'd signal, **wedges the flag forever → all future loads blocked with "please wait,"
  no reset.** Fix: reset in `finally` via a `BusyGuard` context manager; don't move these piecemeal
  (GC-ref lifetime is coupled to the closure). *(→ Phase 5 / E9; add BusyGuard there.)*
- **`processEvents()` (16 sites) interleaved with `_state` mutation** (e.g. @2181 mid-`_do_resegment`)
  re-enters the loop while arrays are half-updated → non-deterministic corruption invisible to
  headless tests. Treat every `processEvents` in a mutator as a re-entrancy point; prefer
  worker+queued-signal. *(→ Phase 5 / E18.)*
- **Definition-order dependence:** `except NameError` (8×) and the `_state.setdefault("fl", {...})`
  nested-default shape **duplicated at 4 sites** (@7604/11363/11446/12411) that will drift; @7667
  `KeyError`s if @7604 hasn't run. Fix: a typed `FLState` built once at init. *(→ E11.)*

**P2 — smells that will drift (cheap, high-value early wins):**
- **Point-in-polygon reimplemented 3× and already inconsistent** — `MplPath(...).contains_points`
  at @707–708 (region), @1483–1492 (scatter gate; ANDs with `finite`), and the include path (does
  not). This *is* the exported-target definition. Extract a tested `cells_in_polygon(centroids,
  verts) -> set[int]` and replace all three. **Small, safe, high-value — a good first leaf
  extraction.** *(→ add to Phase 1.)*
- **Op-registry `lambda: None` fallbacks hide missing wiring** — `_explore_ops.get("get_art",
  lambda: None)()` etc.; an unregistered data-producing op silently returns `None`/persists a stale
  snapshot. Use a typed protocol populated at construction; never `lambda: None` a data op. *(→ E12.)*
- **`print`-to-invisible-console is the primary error channel** (116 `except: pass`). *(→ E10.)*

**P0 — potential scientific-integrity issues (VERIFIED before inclusion):** see **§3.3**.

### 3.2 Big-data / analysis-systems computer scientist — data model, scaling, ML

Verdict up front: the pure-logic layer is genuinely good (small, tested, Qt-free; permutation
stats done correctly), but **the data model is an untyped in-RAM dict with no on-disk analysis
store, the pipeline assumes everything fits in memory and runs single-threaded, and the ML pipeline
does not exist as committed code.** The three themes below are the backbone of Phases 6–8.

**(a) Data model — `art` dict → an AnnData-shaped core.** `art` (a plain dict @13708) is mutated
field-by-field on the main thread with **hand-maintained row-alignment** across `ids/spectra/xs/
area/fl[ch]` — one missed alignment = silently mismatched cells in a statistic. It is an
observations×features matrix and its layers, reinvented. Adopt the scverse domain standard
(literal mapping): `spectra`→`.layers["preprocessed"]`, raw means→`.layers["raw"]` (**co-primary
raw/preprocessed becomes free, not recomputed in the Group-Stats worker**), `wn`→`.var`,
`ids`→`.obs_names`, `xs/ys/area/gate_group/fl[ch]`→`.obs`, `point_spectra`→a second point-level
dataset, embeddings→`.obsm`, preprocessing params + git commit + exclusions→`.uns["provenance"]`.
Strangler seam: a `SpectralDataset` (thin dataclass over AnnData) built *by*
`build_art_from_merged`, with an `.as_art()` shim so all ~15 consumers migrate one at a time.
*(→ E17 / Phase 6.)*

**(b) Scaling — where it breaks, in priority order.** Spectra are **not** the bottleneck (tens of
MB today); **images and the study dimension are:**
- **FATAL — the whole gigapixel BF stays in RAM** (`_state["bf_img"]` @8965, ~3.2 GB at 800 Mpx,
  re-read whole on save). Display is correctly downsampled, but the full float32 array is live all
  session → at 10× area = 30 GB and the app dies. Fix: memmap / pyramidal OME-Zarr backing; only
  overview + current tile live. The LOD machinery already exists — it needs a lazy store. *(→ Phase 7.)*
- **FATAL at study scale — one session = one sample, one process.** No sample/batch axis; `art`/
  `_state`/`band_results` are single-sample singletons. **This is the biggest gap for where the
  science is going (multi-batch live/dead ML).** Fix: `sample_id`/`batch_id` as first-class `.obs`
  columns; per-sample AnnData under one study directory. *(→ Phase 6/7; prerequisite for Phase 8.)*
- **SERIOUS — single-threaded per-spectrum Python preprocessing** (`whitaker_hayes_despike` loop
  @preprocess.py:62; per-spectrum arPLS @222–224). Tens of minutes at 250k+ spectra on one core.
  Fix: vectorize despike across the batch + `joblib.Parallel` the baseline (10–50× win, behind the
  existing fit/transform API). *(→ Phase 7 — self-contained, high ROI.)*
- **SERIOUS — npz/zip isn't lazy** (`write_merged_npz` full `np.stack` in RAM). Move the analysis
  store to h5ad/Zarr (chunked, Blosc/Zstd, backed partial reads); keep the zip as a portable export.
- **Credit — already mitigated (do not re-solve):** overview+LOD, float32, and the hash-gated
  incremental atomic save (`session_incremental.py`) is genuinely well-engineered.

**(c) ML systems — greenfield; build it leakage-safe from day one.** Grep of `src/` for `roc_auc`,
`cross_val`, `train_test`, `GroupKFold`, `Pipeline`, `.predict` → **nothing**; the AUC~0.69/ρ~0.42
live-dead baseline is exploratory, never committed. When built (Phase 8): **split by BATCH not
cell** (`StratifiedGroupKFold(group=sample_id)` — cells in one sample are correlated; random
cell-split leaks and inflates AUC; the single-batch ~0.69 can't estimate generalization);
**preprocessing INSIDE the CV fold** via an sklearn `Pipeline` (`RamanPreprocessor` is already
fit/transform/get_params/picklable — currently leakage-free *by luck* because its steps are
per-spectrum, but any future cross-cell step would leak); **seed everything**; **persist the fitted
Pipeline stamped with feature-set + preprocessing params + training sample_ids + git commit + seed
+ library versions**; inference writes to `.obs["viability_pred"]`. New pure `ml_pipeline.py`,
Qt-free + unit-tested, mirroring `group_stats.py`.

### 3.3 Correctness findings from the audit (verified against the code)

The skeptic flagged four "scientific-integrity" P0 items and the big-data pass flagged one
reproducibility gap. Because "your data may be wrong" is a serious claim, each was **adversarially
verified against the real code** before inclusion (checking reachability from the *current*
workflow, since much of the flagged code lives in the legacy explorer).

**Result: only one is a genuine live issue.** Most alarming claims were false in the live path —
the flagged code is largely in the dead legacy explorer. This is why the verification pass exists:
a false "your data is wrong" alarm is itself a harm.

| Flagged claim | Verdict | Live-data impact | Disposition |
|---|---|---|---|
| Background-subtract toggle silently no-ops | **REFUTED** | None — toggle + rebuild share the same persistent `_state`; the `or {}` throwaway only fires when no data is loaded (build is a no-op then anyway). | Note only |
| Dual `um_per_px` → two cell areas | **DEAD CODE** | None — the config-derived area (`fl_um_per_px`) lives only in the legacy explorer; the live Explore axis + target export use landmark-fit `um_per_px` (`abs(cal.transform.a)`) exclusively. | Delete legacy region (Phase 9) |
| `band_integral` untested / bad default / off-by-one | **SMELL, not a bug** | None — the slice math is correct (inclusive window `i0:i1+1`, no double-count); the *production* intensity path is `cell_data.band_mean_per_cell`, which **is** tested; every caller passes `subtract_bg` explicitly. | Add `test_bands.py` + make `subtract_bg` keyword-only (preventive) |
| Session load silently degrades | **INTENTIONAL, improvable** | Low — a normal save→load loses nothing and announces each restore in the GUI; the only gap is that a *corrupt/schema-drifted optional* field is skipped with a stdout-only `print` (invisible in-GUI). The "alters background subtraction" claim is **false** (bg-subtract reads `kind=="blank"` acquired spectra, not restored `blank_px`/`blank_ids`). | Small fix: surface skipped fields as one orange `_log` warning |
| **Saved results omit preprocessing params** | **CONFIRMED LIVE BUG** | **Real reproducibility gap** — Group-Stats + all 3 Ask templates stamp grouping/correction/n_perm/git_commit but **not** the preprocessing config (baseline λ/method, crop, SG window, normalization) that determines which wavenumbers are significant. A saved result can't be reproduced from its own stamp — and these feed paper methods. | **Fix soon** (Phase-0 quick win) + notebook entry |

**Bottom line: no current quantitative result the user sees — Explore cell areas, band intensities,
background subtraction — is being computed wrong.** The single genuine live gap is reproducibility
*metadata* on saved results (the last row); #4 is a small robustness nicety; the top three are
roadmap notes / dead-code cleanup, not data problems.

### 3.4 Cross-cutting agreements (both perspectives, independently — highest confidence)

1. **Characterize before you refactor.** Both open with a behaviour-locking-tests-first gate
   (skeptic: `test_bands`, session round-trip, resegment-consistency, `cells_in_polygon`; big-data:
   golden `build_art_from_merged` + a full Group-Stats/Ask fixture run). Do both — different seams.
2. **Band math is load-bearing and under-tested** — the single highest-value characterization test.
3. **The untyped mutable state is the root defect at two layers** (`_state` dict *and* `art` dict,
   both with hand-maintained alignment). Same cure: typed dataclass at the core, pydantic at the
   persistence edge, introduced as a Strangler shim.
4. **Persistence must move to a validated schema** with loud failure (silent partial load + missing
   save-side params); keep the zip as export only.
5. **Silent failure is the dominant risk mode** — route errors to a visible sink; fail loudly on
   data-producing paths.
6. **Reproducibility gaps are `RESEARCH_NOTEBOOK.md`-worthy** (dual `um_per_px`, band math, session
   load, missing preprocessing params in provenance) per CLAUDE.md.

No direct disagreements between the two reviews; every overlap is reinforcing.

---

## 4. Testing & safety-net strategy

The single biggest risk is **silently changing a scientific result.** Defenses, in build order:

- **Golden-master fixtures first.** Capture current outputs on a small fixture session and assert
  equality after each refactor: (P0) session save→load→save round-trip; (P1) the µm↔pixel inverse
  transform; (P2) `analysis_ingest` frozen `art`; (P3) rendering-decision arrays; (P4) blank/band
  placement. These encode "what it does today" — exactly what a behaviour-preserving refactor must
  not change.
- **Grow pure-logic unit tests** as logic is extracted (existing pattern).
- **Presenter tests without Qt** once logic is separated: call the controller with a fake state,
  assert the decision.
- **pytest-qt integration smokes** for thin views (headless/offscreen), plus the existing
  offscreen skip-guard for the GL-dependent napari canvas; wire an opt-in software-GL CI job so the
  10 dock tests actually run somewhere.
- **Keep every new test headless** so the whole net runs unattended in CI.

**Untested scientific leaves to cover before touching them** (root of the data graph — every
quantitative result flows through): `registration`, `preprocess`, `bands`, `raman_io`,
`segment_mosaic` (seam-dedup). These are independent of the Qt refactor — do them in parallel.

---

## 5. The roadmap (phased milestones)

Sequencing rationale: **do the zero-`_state`-capture leaf extractions + the safety net FIRST** (they
buy momentum and coverage without touching the god-dict), then **type `_state` (E11) as the gate**
for the window-builder class work, then the **data-model + scaling + ML tracks.** IDs (E1–E18) map
to the audit's extraction units.

### Phase 0 — Safety net & tooling  *(do first; no `_state` dependency)*

- [x] **E2 · Test tooling.** *(2026-07-07)* Added `pytest.ini` (`testpaths = src`) + `src/conftest.py`
  centralizing the `sys.path.insert(HERE)` boilerplate (14 files) and the headless
  `QT_QPA_PLATFORM=offscreen` default. Coverage left **opt-in** (`pip install pytest-cov` then
  `pytest --cov=src src`) so the suite runs without the plugin. *Verified:* `pytest` (no args) →
  341 passed, 10 skipped — identical baseline.
- [x] **E10 · Logging infrastructure.** *(2026-07-07 — added `app_logging.py`: `get_logger(name)`
  returns the shared `raman` logger (or a child), configured once with a stdout handler (stdout is
  already captured to app_log.txt); `add_sink()` lets the in-app `_log` attach later. Additive/pure,
  no `napari_explorer` change → no launch needed. `test_app_logging.py` (5) green.)* Did **not**
  mass-rewrite the 287 bare-excepts — those downgrade to `logger.exception(...)` incrementally as
  each region is extracted.
- [x] **P0 · Session round-trip golden. DONE** *(2026-07-09.)* `test_session_io.py` now writes a
  bundle via `write_session_zip(data)` and reads it back via `read_session(zip)`, asserting the stored BF
  bytes are byte-exact, the labels + nucleus-mask arrays survive, and the manifest (incl. the write-time
  sha256 stamp) round-trips. Uses a synthetic in-`tmp_path` bundle rather than a checked-in fixture zip
  (self-contained, no binary golden), which is enough to lock the write→read on-disk contract. Since E6
  already landed, this both validates that extraction and guards future serializer changes. Suite→567.
- [x] **P1 · µm↔pixel inverse extraction.** *(2026-07-08 — plan
  `docs/superpowers/plans/2026-07-08-um-pixel-inverse-extraction.md`; notebook entry same date.)*
  Extracted the stage-µm→pixel inverse (reimplemented identically at the two `_um_to_xy` closures,
  the export "Run" path and the load/preview path) into a single pure
  **`registration.apply_inverse_similarity(t, pts)`** — deviating from the suggested
  `landmark_fit.stage_um_to_pixel` because the inverse of `apply_similarity` needs the
  registration-private `_apply_flip` and belongs beside its forward twin (one flip convention,
  `(H, W)`). Golden-tested as the exact inverse (pixel→stage→pixel ≈ identity, all flip/rot cases,
  both directions) + a behaviour-lock vs the old closure formula. Both closures now call it;
  behaviour-preserving (same algebra + `(H, W)` flip). Suite 443→446 passed, 10 skipped; commit
  per task (A registration primitive / B napari dedup). **Note (separate, still open):**
  `warp_image_into_target_frame` unpacks `source_size` as `(W, H)` — the previously-characterized
  image-warp transposition — deliberately NOT touched here (different function, own task).
- [x] **P2 · `analysis_ingest` frozen-art golden.** *(2026-07-08.)* The field-level pinning was
  **already present** — `test_analysis_ingest.py` (13 tests) pins ids/wn/spectra/point_spectra/
  centroids/area/gate_group + exclusions/background/empty-art + a real-preprocessor crop, and
  `test_group_stats.py`/`test_ask_summary.py` cover the downstream stats. Added the one genuinely
  missing piece: an **end-to-end handoff** test (`test_build_art_feeds_group_stats_end_to_end`) that
  runs `build_art_from_merged` → `group_stats.permutation_test` on one fixture (6 cells, live/dead,
  a +0.5 bump at one wavenumber) and asserts the observed `delta` reproduces the injected difference
  at the right index + is seed-deterministic — pinning that the art fields feed the stats correctly.
  (Used in-test fixtures + a stub preprocessor rather than an on-disk `.npz`, since the repo doesn't
  track data and the mapping — not the preprocessing math — is what P2 pins.) Suite 464→465.
- [ ] **P5 · Re-segment consistency golden.** Load a fixture session → re-segment → assert scatter/
  gate/group/selection stay consistent (this exercises the `_do_resegment` `nonlocal` cluster that
  no current test touches, and must pass before any downstream extraction). *Risk:* medium.
- [x] **Quick win · Preprocessing params in result provenance** *(the one CONFIRMED live bug — §3.3)*.
  **DONE 2026-07-09.** All four save stamps (Group-Stats `_save` + the three Ask templates) now record
  `params["preprocessing"] = preprocessor_from_config(cfg).get_params()` via a small tested `provenance.py`;
  Group-Stats also records the co-primary raw-arm note + the per-variant preprocessing behind the
  sensitivity agreement. Methods scope = maximal provenance (base preprocessed arm + raw note + variant
  params). **Also fixed (surfaced by this work):** the `poly+L2` sensitivity variant used
  `baseline_method="poly"` (not a supported method) so it was silently dropped — the sensitivity had run
  on 2 variants, not 3. Changed to `imodpoly` (per Herb), verified to construct + fit/transform, so a
  genuine third polynomial-baseline arm now runs. `test_provenance.py` (7); notebook entry added; suite
  548→555. *(Original diagnosis:)*
  Saved Group-Stats (`_save` @~4037) + all three Ask (`_ask_save` @~4701, ~4743, ~4768) stamps omit
  the preprocessing config that determines which wavenumbers are significant, so a saved result is
  **not reproducible from its own stamp** (feeds paper methods). `cfg` is in scope in each builder
  closure, so `params["preprocessing"] = preprocessor_from_config(cfg).get_params()` is mechanically
  easy. **BUT there's a real methods decision to make first (needs Herb):** Group-Stats runs a
  *sensitivity analysis across preprocessing variants* (arpls+L2 / arpls no-L2 / poly+L2, built in
  `_variant_factories` @3804 from the base `cfg`) under the RAW+PREPROCESSED co-primary methodology —
  so decide whether to record (a) just the base `cfg` params, (b) the per-variant params, and (c) a
  note for the raw arm. Record enough that a reader can reproduce the exact significant bands.
  **Add a `RESEARCH_NOTEBOOK.md` entry** (quantitative-provenance change). *Depends:* the methods
  decision above. *Risk:* low (additive metadata; changes the saved-result JSON shape).
- [x] **Quick win · Surface skipped session fields. DONE** *(2026-07-09.)* `session_io.read_session` now
  accumulates every optional field whose read try/except fired into `bundle["skipped"]` (all 18 read-side
  datasets — labels, masks, band results, FL image, cells, gates, polys, blanks, layer display, scale
  bar, …), and `_apply_session` emits one orange `_log("Session loaded, but these could not be restored:
  …")`. So a corrupt / schema-drifted partial load is now visible in the GUI, not just a console `print`
  the scientist isn't watching. Keeps the don't-abort resilience. 2 tests (corrupt labels → skipped;
  clean load → nothing skipped). Suite→574.
- [ ] **Coverage-first for scientific leaves** *(parallel track, independent of the Qt work):*
  - [x] `test_preprocess.py` — despike / baseline / normalize (these set reported intensities).
    *(2026-07-07 — 17 tests: Whitaker-Hayes despike math, crop/fit validation, the full
    transform pipeline, L2/zero-row handling, config filtering, and pickle round-trip = the
    model-persistence contract.)*
  - [x] `test_registration.py` — similarity fit + warp round-trips. *(2026-07-07 — 12 tests: fit
    recovery, apply/analytic-inverse identity, flip conventions, mirror fit, warp identity/flip,
    overlay. Flagged a latent bug: `warp_image_into_target_frame` unpacks `W, H = source_size`
    while `fit_similarity`/`_apply_flip` unpack `H, W` — opposite order; only bites non-square
    images with a flip. Characterized-with-NOTE, not fixed. → see the 2026-07-07 progress-log entry.)*
  - [x] `test_bands.py` — `band_integral` (defines chemistry-image intensities). *(2026-07-07 — 7
    characterization tests: inclusive window / no off-by-one, linear-baseline removal, peak-area
    recovery, edge clamping, keyword-only `subtract_bg` default. `subtract_bg` already keyword-only,
    so no signature change needed.)*
  - [x] `test_raman_io.py` — WITEC ASCII parse (format change breaks everything). *(2026-07-07 —
    10 tests: parse shapes/dtypes/values, header coercion, error cases, to_grid, interim round-trip.)*
  - [x] `test_segment_mosaic.py` — seam-dedup (pure, untested). *(2026-07-07 — 11 tests: core-block
    partitioning, array reader, seam-straddling cells counted once, half-open centroid rule,
    choose_block_size CPU/GPU clamping, cells_to_stage. Cellpose not invoked.)*
  - **Coverage-first leaf track COMPLETE** (bands, preprocess, registration, raman_io, segment_mosaic).

### Phase 1 — Zero-capture leaf extractions  *(momentum; depends only on Phase 0 tooling)*

- [x] **E1 · bootstrap extraction.** *(2026-07-07 — GUI-launch CONFIRMED: a real open/close wrote a
  paired `session start` + `session end (clean)` to logs/crash.log after the extraction.)*
  Extracted the self-contained **crash-logging cluster** (`_CRASH_FH` + write/wrap/install) to a
  new `crash_logging.py` (`install_crash_logging`/`wrap_excepthook`/`write_session_end`); the
  monolith imports it under the old aliases and no longer touches `_CRASH_FH` directly. **The
  order-sensitive preamble stays put by design** (numba / `QT_API` / UTF-8 / timing at lines ~27–95
  MUST run before qtpy/numba import — moving it risks unverifiable startup breakage). *Verified
  headless:* `import napari_explorer` OK; `test_crash_logging.py` (5) green; suite 402 passed.
  **Pending: launch the app once** and confirm `logs/crash.log` still logs a "session start" (and a
  "session end (clean)" on normal close). *(Splash/`_t_mark`/`_force_utf8_stdio` left in place — a
  later E1b can move `_sample_points_for_cell` if desired.)*
- [x] **E1b · point-in-polygon audit + export hull-filter dedup.** *(2026-07-08 — plan
  `docs/superpowers/plans/2026-07-08-e1b-hull-filter-unify.md`.)* **Reframed after investigation:** the
  audit's `cells_in_polygon` **already exists** (`fl_channels.py`, outline-aware) and is the unified
  region/include gate (`:9482/:9487`) — the named goal was already done; the audit's "3 inconsistent
  sites" (@707/@1483/include) are in the **legacy napari-canvas explorer** (Phase-9 delete). The other
  live point-in-polygon uses are genuinely different and left alone (Explore scatter-ROI gate `:14217`,
  click hit-tests `:9519`/`:11728`, a diagnostic dot-count). **The real remaining duplication — the
  export hull-filter** (keep cells whose centroid is inside the landmark hull, the no-targets-beyond-
  fiducials rule), copied identically at `:8189`/`:11890` — was extracted to
  `landmarks.cells_inside_hull` and both copies replaced (guards kept → byte-identical control flow).
  Behaviour-preserving (golden behaviour-lock + a focused adversarial review confirmed the exported
  cell set is unchanged). Suite 460→464 passed, 10 skipped; commit per task. *(Minor follow-up: the
  `:9519`/`:11728` point-in-cell hit-test is a second small duplication, left because `:9519` is
  entangled with the nearest-centroid fallback.)*
- [~] **E3 · `embedding_cache.py`.** *(2026-07-08 — plan
  `docs/superpowers/plans/2026-07-08-embedding-cache-extraction.md`; site-mapped by a subagent first.)*
  Extracted the near-pure embedding logic to `src/raman/analysis/embedding_cache.py`: `data_fingerprint` (cache key),
  `cache_key`, `embedding_params_str`, `embedding_fit` (umap/tsne, `random_state=42`), and
  `load_embedding`/`save_embedding` (path + shared `threading.Lock` passed in; RMW merge preserving
  other methods' entries; float32 downcast; None-path disables caching). The closure keeps
  `_embedding_cache_path` (config-dependent) + `_embed_cache_lock` and delegates via one-line wrappers;
  the 3 pure fns become aliases so every call site is unchanged. `_precompute_embeddings` + the Qt
  signal/tab plumbing stay. Copied verbatim → behaviour-preserving; 7 golden/round-trip tests. Suite
  446→453 passed, 10 skipped; commit per task (A module / B wiring). **AWAITING launch-verify** (batch
  with the E11 shim): open PCA/UMAP/t-SNE tabs render; reopen → served from cache; re-segment →
  recompute (fingerprint changed). *(PCA stays inline in `_build_pca` — uncached, no seed — out of
  scope; embedding_fit is umap/tsne only.)*
- [~] **E4 · `results_snapshot.py`.** *(2026-07-08 — plan
  `docs/superpowers/plans/2026-07-08-results-snapshot-extraction.md`.)* Extracted the pure core of
  `_compute_results_snapshot` → `results_snapshot.compute_snapshot(art, band_ab, groups)` (finite
  filter, band A/B, area, group, PCA, KMeans(3, `random_state=42`)) and `_results_snapshot_csv` →
  `results_snapshot.snapshot_csv` (verbatim). The closure keeps the Qt/bridge preamble (open Explore +
  autobuild + gather art/band_means/groups) and delegates; the CSV fn is aliased. Only caller is the
  session-save path. Behaviour-preserving; 7 tests (incl. the n=2 PCA-clamp edge quirk). Suite
  453→460 passed, 10 skipped; commit per task. **AWAITING launch-verify** (batch with shim/E3): save a
  session with a targeted scan → the results_snapshot + CSV persist and reopen identically.
- [x] **E7 · overlay rendering — RECLASSIFIED to dead-code deletion.** *(2026-07-08.)* Investigation
  found the *array-producing* targets are **dead**: `_build_coverage_rgba`, `_build_nucleus_rgba`, and
  `_nucleus_contour_xy` are defined but have **zero call sites** (grep across all `src/`, incl. tests) —
  the rendering moved to VECTOR paths (`_render_cell_fills` builds `QPainterPath`s using the already-
  extracted `cell_fill.py`; `_show_nucleus_overlay` uses a `QPainterPath` fill+outline). So there was
  nothing pure left to extract into `overlay_render.py`. Deleted the 3 dead functions (~77 lines) and
  fixed two stale comments; the `_coverage_item` raster overlay stays (created but permanently hidden)
  as harmless Qt plumbing. Suite unchanged (dead → no test touched them). **P3 (rendering-decision
  golden) is moot** — the arrays it would have pinned no longer exist; the live vector path's status
  logic is already tested via `cell_fill.py`.
- [x] **E8 · blank/band-plan pure logic.** *(2026-07-08.)* **Reframed:** the numerics these functions
  targeted are ALREADY in sibling modules (`focal_bands.assign_bands`/`band_index_field`/
  `bin_blanks_to_bands`, `blank_ids.synced/assign_fresh`, `targeting.pick_blank_pixels`,
  `registration.apply_similarity`), so `_compute_band_plan` + `_auto_pick_blanks` are Qt/`_state`
  orchestration glue with no clean pure core left to extract. The one genuine remaining pure core —
  the **export blank-target definition** — was extracted: `targeting.build_blank_targets(blank_px,
  cal_transform, fac, blank_ids, blank_seq) -> (targets, ids, seq)` (parallel to E1b's
  `cells_inside_hull`), with `_build_blank_targets` now a thin `_state`-glue wrapper. 4 golden tests
  (mapping/name/kind, fac scaling, empty no-op, id reuse). Behaviour-preserving; suite 488→492.
  *(The `_compute_band_plan`/`_auto_pick_blanks` glue only decomposes further via the E13 class work.)*

### Phase 2 — Type the state  *(the master unblock for the class work)*

- [ ] **E11 · Typed `AppState` dataclasses.** Replace the string-keyed `_state` dict with one
  `@dataclass` per concern under an `AppState` aggregate — **leaf-first migration order:**
  - [x] `DisplayState` (model + serialization) — `BlankState`, `CalibrationState` next.
    *(2026-07-07 — sub-plan `docs/superpowers/plans/2026-07-07-typed-appstate-display.md`. Task A:
    `app_state.py` `DisplayState`+`AppState` defined & tested (5). Task B: session save/restore of
    view_flip_h/v/view_rot/subtract_background routed through DisplayState (suite 412; awaiting a
    launch-verify save/reopen). Task C (full dict-view shim) DEFERRED as over-engineering for 6
    trivial keys — revisit the shim vs. typed-accessor choice on a high-value concern.)*
  - [x] `FLState` (replaces the nested `_state["fl"]` mini-dict). *(2026-07-07 — sub-plan
    `docs/superpowers/plans/2026-07-07-typed-appstate-fl.md`. Task A: `FLState` (rot/channel_names/
    orig_name/gates) + module-level `sanitize_gates` + `new_state_dict()` factory + `AppState.fl`,
    `test_app_state.py` 5→12. Task B: both FL serialization surfaces — the fl manifest
    (rot % 4 + channel_names) and `fl_gates.json` (sanitized gates) — routed through FLState on save
    & restore; the 3 duplicated `{stack:None,rot:0,channels:[]}` default literals (7540/11303/11386)
    collapse to `FLState.new_state_dict()`. Suite 419. Model + serialization only; dict-view shim
    DEFERRED as for DisplayState. **Launch-verified 2026-07-08** — FL image/rotation/channel-name by
    Herb; the gate path proven against his real saved session (`fl_gates.json` written + restore
    round-trips losslessly). Surfaced a pre-existing gate gap (name-keyed gates orphan on channel
    rename; no gate indicator) → follow-up: re-key gates by channel index.)*
  - [~] `AnalysisState` + **the dict-view shim (keystone)**. *(2026-07-08 — spec
    `docs/superpowers/specs/2026-07-08-typed-appstate-shim-design.md`, plan
    `docs/superpowers/plans/2026-07-08-typed-appstate-shim.md`. Model+serialization landed earlier
    (slice 3A). This session built the shim: `AppState` is now a `collections.abc.MutableMapping`
    routing the 8 AnalysisState keys onto `self.analysis` and everything else to a permissive
    `_extra`; `_state` constructs via `AppState.from_runtime(...)` and is published by identity;
    the 5 scattered `band_field`/`band_fill_rgba = None` sites are wrapped behind
    `invalidate(fill_only=)` (preserving the verified asymmetry). De-risked by a 746-site discovery
    workflow + a 4-lens adversarial review of the diff (zero findings, SAFE TO LAUNCH). Suite 443
    passed, 10 skipped; commits per step. **AWAITING Herb launch-verify** — then `[x]`.)*
  - [x] `ImageState`, `SegmentationState` **LAST** (`bf_img is None` and `mosaic_cells` are the
    highest-fan-in hubs — ~40 and ~50 read sites). *(2026-07-09 — the **typed-holder + routing half
    is DONE and harness-verified.** `ImageState` (bf_img/bf_path/bf_orig_name/bf_base_levels/um_per_px)
    and `SegmentationState` (labels/mosaic_cells/nucleus_mask/nucleus_manual_mask/nucleus_cell_status)
    are runtime-only dataclasses — NOT manifest-serialized (the arrays round-trip via the session zip),
    so no to/from_dict — routed through the `AppState` shim so every legacy `_state["bf_img"]`/
    `_state["mosaic_cells"]` access is unchanged. `mosaic_cells` uses `default_factory=list` because a
    routed key is always "present" (setdefault returns the field, never inserts) and the manual-cell-
    draw path does `_state.setdefault("mosaic_cells", [])` then appends. Pre-verified safe: grep found
    no `in`-membership guards, no `del`/`pop`, and no `mosaic_cells is None` checks that routing would
    flip. app_state tests 29→31; full suite 578→580; **all 11 GUI goldens still pass** — the
    interaction golden loads Herb's real session and renders the BF mosaic + segmented cells through
    the routed path byte-identically.)* The live-code typing is **done**; the once-planned
    `SegmentationResult` object for the `_do_resegment` `nonlocal` cluster is **reassigned to Phase 9
    (dead-code deletion), not built here** — a 2026-07-09 liveness trace (subagent, read-only) proved
    that `_do_resegment` + the whole scatter/gate/re-segment block (`main()` ~700–2300) is the **old
    "Setup" mode**, superseded by `explore_window.py`/`results_window.py`, hidden at startup
    (`_setup_action.setVisible(False)` @5596; app lands on Targeting Setup @5621), reachable only via
    File ▸ Show Hidden Menus, and the code comment @5579-5583 already nominates it for deletion.
    Wrapping a to-be-deleted nonlocal cluster in a new type is net-negative; when the Setup mode is
    removed in Phase 9, its `nonlocal` cluster goes with it. *(Phase-9 caveat from the trace: the
    cellpose **re-segment** button appears to live ONLY in this legacy `_seg_dock` — confirm the
    re-segment capability exists elsewhere, e.g. `targeting_window.py`, before deleting.)*
  - Keep `AppState` **dict-like (shim)** during the transition so the bridge and save/restore mapper
    migrate incrementally. Separate a `RuntimeFlags`/glue object for QThread refs, dialog handles,
    async flags, and the smuggled `_update_acq_estimate` callback — these are **not** domain state.
  *Hazards to preserve (do not regress):* in-place mutation is load-bearing (mutable dataclass
  fields, not frozen); `measured_ids` is used as both `None` and `set()`; the bridge publishes the
  identical object; scattered manual cache invalidation → move behind `invalidate()`; `band_plan`
  vs `stitch["plan"]` name collision — type as distinct. *Depends:* P0 (save/restore must migrate in
  lockstep). *Risk:* high — the keystone; do it in the leaf-first sub-steps above, each green.

### Phase 3 — Window builders → controller classes  *(depends: E11)*

- [x] **E12 · Typed bridge interfaces.** *(2026-07-08 — plan
  `docs/superpowers/plans/2026-07-08-typed-bridges.md`; adversarially-verified bridge map.)* **Phase 1
  DONE (additive, zero runtime risk):** new `src/raman/app/bridges.py` — `ExploreDataSource(_explore_ops)` +
  `TargetingBridge(_targeting_shared)` typed facades that wrap the live dicts and centralize each op's
  correct fallback (`get_art()` → None matching the old lambda so migration is 1:1; commands no-op;
  `.state` by identity). **Phase 2 DONE:** all consumer reads migrated to the facades — every
  `_explore_ops.get(name, …)()` (22 data-op sites + 5 autobuild + set_selection) → `_explore_source.*`,
  and ~32 `_targeting_shared.get("state")` → `_targeting_bridge.state`, plus the `show_nucleus_points`
  + `export_targets` immediate callbacks. The typed facades are now the consumer INTERFACE; the dicts
  remain only as the internal registry the facades wrap (op/callback registrations, the `state`
  publish, and the 3 deferred `reapply_*` orient callbacks that pass the callback object to
  `QTimer.singleShot`). A 3-lens adversarial review returned **SAFE TO LAND** (all sites 1:1;
  `.state` identity+value preserved; commands' guards/try-except preserved). Suite 488, unchanged.
  **Remaining for E13:** hand each window builder its facade in its constructor (that's the
  builders→classes work); dormant `get_gate_group` + the placeholder-clobber cleanup ride along.
  *Marked done as an interface* — the untyped dict is no longer the consumer surface. *Depends:* E11.
- [x] **E13 · Four window builders → classes. COMPLETE** *(2026-07-09 — done blind, per Herb, with a
  per-builder safety recipe: exhaustive dependency map → extract to a TOP-LEVEL class taking explicit
  deps (so a missed capture is a LOUD NameError, not a silent scope collision) → HEADLESS offscreen
  smoke test (the pure-Qt/pyqtgraph panels build without the napari GL canvas that makes the dock tests
  skip) → adversarial review / byte-identity proof. main() keeps a thin delegator so call sites are
  unchanged. Result: `napari_explorer.py` ~16k → 5,677 lines; the four builders (10,338 lines) now live
  in `analysis_panel.py` / `results_window.py` / `explore_window.py` / `targeting_window.py`.)*
  **Stage A DONE — `AnalysisPanel` (`src/raman/analysis/analysis_panel.py`):** the analysis/Results tab dispatcher
  (`_make_analysis_panel`, 380 lines). The four per-tab builders (Ask/Clustering/Heatmap/Group-Stats)
  stay as closures in `main()` and are **injected as callables** (their deep capture surface never
  touches the class); `results_tab_state` shared by reference; `rehydrate()` stub for E16. 6-test
  offscreen smoke suite; adversarial review = faithful/behaviour-preserving; suite 492→498.
  **Stage B DONE — `ResultsWindow` (`src/raman/analysis/results_window.py`):** the Results-mode central-widget builder
  (`_open_results_window`, 293 lines → a controller class). Seven `main()`-captures injected explicitly
  (incl. the easy-to-miss `_apply_selection_to_scatter`, buried in `_refresh`, and `_results_embcache_path`
  — both callables); `_results_windows`/`_results_state` shared by reference and mutated in place; the
  `_reveal_results` bound method still published into `_targeting_shared["reapply_results_orient"]` for
  `main()`'s `_switch_to_results`. Every captured closure-local became a `self._` attr, so the runtime
  handlers (`_redraw_bf`/`_refresh`/`_on_bf_click`) are **exercised directly** by the 8-test offscreen
  smoke suite (a build-only test can't catch a `self.`-miss in a handler). The napari-touching siblings
  (`_populate_results_panel`/`_switch_to_results`) deliberately stay in `main()`. Verified: adversarial
  review + a normalized line-diff vs `git HEAD` (every original code line survives; the only "dropped"
  lines are the function-local imports hoisted to module level); suite 498→506. `rehydrate()` stub for E16.
  **Stage C DONE — `ExploreWindow` (`src/raman/app/explore_window.py`):** the Explore-mode central-widget builder
  (`_open_explore_window`, ~2000 lines). Too large to flatten safely, so a different (safer) transform:
  the body was moved **verbatim** — all 86 nested closures + the `_ExBuildSignals` QObject stay nested
  inside `open()` — and only the capture surface changed. `symtable` proved that surface is exactly 8
  free vars (`cfg`, `viewer`, `_cluster_palette`, `_explore_ops`, `_precompute_embeddings`,
  `_targeting_bridge`, `_targeting_shared`, `_explore_windows`), all read-only in scope; `open()` opens
  with an 8-line capture-binding preamble rebinding them from `self` to locals, so the ~2000 lines below
  are byte-for-byte identical to the original. The `_explore_windows` singleton is instance-owned
  (nothing else in `main()` referenced it); `_explore_ops` is still mutated in place (same dict backing
  the `ExploreDataSource` bridge). Verified: `symtable` capture proof + a byte-for-byte diff of the moved
  body vs `git HEAD` (identical, preamble aside) + `py_compile` + a 3-test offscreen smoke suite (real
  shell build, singleton reuse, in-place `_explore_ops` wiring); suite 506→509. `main()` keeps a thin
  `_open_explore_window` delegator so all three call sites are unchanged.
  **Stage D DONE — `TargetingWindow` (`src/raman/targeting/targeting_window.py`):** the Targeting Setup builder
  (`_open_targeting_setup_window`, ~7800 lines — the giant: 213 nested functions + 3 nested classes).
  Same size-safe verbatim-body + capture-preamble transform as Stage C. `symtable` gave the exact
  capture set — 12 free vars, all read-only — so the ~7800 lines are byte-for-byte identical to the
  original (proven by diff vs `git HEAD`); only the 12-line preamble differs. Placement wrinkle: 3 of
  the 12 captures (`_compute_results_snapshot` / `_results_embcache_path` / `_results_snapshot_csv`) are
  Results-mode helpers `main()` defines *after* this function, so the instance is constructed lower in
  `main()` (after those exist) while the delegator up top closes over it (late binding; the first call
  is the startup switch, well below). Registries + ops dicts injected by reference and mutated in place.
  Verified: `symtable` capture proof + byte-diff + `py_compile` + a 3-test offscreen smoke suite that
  builds the *entire* panel offscreen (empty AppState), checks singleton reuse, and the guard's
  registry binding; suite 509→512.
  A separate deferred item — migrating the four tab-builders themselves onto AnalysisPanel — needs a
  per-builder audit (deep captures + name collisions) and is NOT part of the builder→class stages.
  *Depends:* E11 + E12 (done).
- [x] **E14 · `AppShell` / `ModeRouter`. DONE** *(2026-07-09.)* Extract `_stash`/`_show_central_override`/
  `_restore_napari_central`/`_switch_to_*`/`_toggle_hidden_menus` + the menubar QActions into a shell
  that holds the four controllers. *Depends:* E13. **TAIL DONE:** the mode registry is now declarative —
  each mode carries a `kind` ('dock' for Setup/Analysis; 'central' for Targeting/Explore/Results/Help) via
  an `app_shell.Mode(name, kind, enter)` spec, with `ModeRouter.kind(name)` + `mode_specs` accessors (the
  seam E15's dispatch can key off). Deliberately NOT folded into a rigid execute-the-template router: the
  modes are heterogeneous (Explore autobuilds *after* styling, Analysis lazily creates + raises its dock,
  Results has a reuse-token cache), so a single template would silently reorder coupled ops — the router
  calls each mode's VERBATIM enter instead. Verified behaviour-preserving by the harness golden (drives
  `router.switch` for every mode; 11 pass) + 1 new unit test. Suite 577→578.
  **FOUNDATION DONE — `CentralWidgetSwapper` (`src/raman/app/central_swapper.py`):** the central-widget swap core
  (`_stash`/`_show_central_override`/`_restore_napari_central` + `_central_swap` state + hidden
  `_swap_holder`) lifted verbatim into a class taking the `QMainWindow` as a constructor dependency — the
  *only* thing that blocked offscreen testing. This is the un-GUI-verifiable heart of the mode layer
  (napari-canvas stash/restore, the ghost/doubled-pixel reparenting invariant, capture-once), so it was
  built harness-first per Herb: an exhaustive branch+hazard map (via workflow) → an 18-case offscreen
  characterization suite (`test_central_swapper.py`) → **mutation-tested** (each top extraction-risk bug
  injected; every one caught — the visible-before-place reorder initially slipped past a state assertion
  offscreen, so TC18 pins the call ORDER directly). Behaviour proven identical to the closures by a
  code-normalized diff vs `git HEAD`. main() now delegates to the class; suite 512→530.
  **APPSHELL SLICE DONE — `ModeStyler` + `toggle_hidden_menus` + `ModeRouter` (`src/raman/app/app_shell.py`):**
  built on the tested swapper. (a) `ModeStyler` — data-driven active-mode marker (name→action loop
  replacing the 6 hardcoded setText ternaries); proven behaviourally identical to the original for all 8
  active values × 6 labels. (b) `toggle_hidden_menus` — the File▸Show/Hide escape hatch, pure QAction
  flip; identical for both start states (the print stays in the main() closure). (c) `ModeRouter` — a
  name→enter dispatch registry owning the swapper + styler and tracking `current` mode (the seam E15's
  canvas-click dispatcher keys off). Each mode's `enter` is the *verbatim* `_switch_to_*` closure — the
  router does NOT impose a generic step order, because the modes have genuinely different sequences
  (Analysis's lazy dock+`raise_`, Explore's `autobuild` after styling, Results' reuse-token cache), so a
  one-template router would silently reorder coupled ops. Every dispatch entry point (6 menubar actions,
  the `_safe_open_*` wrappers, startup landing, load-session) now goes through `switch(name)`; the CORE
  `_switch_to_*` are registered (never the `_safe_open_*` wrappers — that would recurse). 10 offscreen
  tests; adversarial review (call-site/recursion/ordering/faithfulness) clean; suite 530→540.
  **Remaining for E14 (deferred — the coupled orchestration):** folding each `_switch_to_*` body itself
  into a declarative Mode spec (kind=dock|central, docks, central_provider, enter_hooks) — this reorders
  live-viewer/dock operations and is NOT offscreen-verifiable, so it's best done with interactive
  verification, on top of this now-centralized dispatch. *Depends:* E13.
- [x] **E15 · `CanvasClickDispatcher`. DONE** *(2026-07-09.)* Extracted the Targeting BF click handler
  (`_on_plot_mouse_clicked`, now in `targeting_window.py`) into a pure, tested
  `CanvasClickDispatcher` (`src/raman/core/canvas_click.py`): the 8 mutually-exclusive click modes (cell-edit,
  nucleus-edit, region/include polygons, exclude, blank, band, default landmark) became per-mode handler
  closures registered in priority order; `dispatch(event)` routes to the first active one (or the
  default). Handler bodies are verbatim and the priority is identical, so behaviour is preserved; the
  per-handler `event.double()` early-returns replace the original global short-circuit. 7 offscreen unit
  tests for the dispatcher; the targeting-panel offscreen build test still passes (handler wiring intact);
  suite 555→562. *(Note: the app dispatches on several boolean click-mode flags in `_state`, not a single
  `state.mode` — the dispatcher models that as ordered predicates.)*

### Phase 4 — Session I/O hardening  *(depends: E11, E13)*

- [x] **E6 · `session_io.py`. DONE** *(2026-07-09.)* Extracted the two Qt-free halves — `_write_session_zip`
  (1 capture: `_np`) and `_read_session` (5 captures: `_np` + 4 helper closures injected as kwargs) — from
  `targeting_window.py` into `src/raman/session/session_io.py`, verbatim. `symtable` gave the exact capture surface; the
  indent-12→4 dedent was **byte-verified** (re-indent == original), so the moved ~500 lines are
  byte-identical; thin delegators keep both call sites unchanged. `test_session_io.py` (4): module
  contract + a real read of a minimal session zip (manifest + labels decoded through the real path, the
  injected BF decoder invoked, missing optionals graceful). targeting-panel build test still passes; suite
  562→566. The full write→read round-trip over a real BF bundle is P0 (next). *Risk was high (data
  integrity) — mitigated by byte-identity + injected deps + the read test.*
- [x] **Schema versioning. DONE** *(2026-07-09.)* `session_io.read_session` now READS the manifest's
  `schema_version` into `bundle["schema_version"]` and flags a FORWARD-incompatible load (a session
  written by a newer app, `sv > _KNOWN_SCHEMA_VERSION`) into `bundle["warnings"]` + a console warning,
  instead of silently mis-decoding; `_apply_session` surfaces those warnings to the user (orange log).
  Older/missing versions stay best-effort (all sub-datasets are already optional + guarded). The
  `_KNOWN_SCHEMA_VERSION` constant is the branch point for a real migration chain once the layout
  changes. 2 tests (current version → no warning; v99 → flagged). Suite→569.
- [x] **Enforce the `point_spectra` parallel-array invariant on read. DONE** *(2026-07-09.)*
  `pointlist_results.read_merged_npz` now asserts (1) one mean spectrum per `cell_id` and (2) the per-point
  parallel arrays (`point_cell_ids`/`point_sub`/`point_kinds`/`point_spectra`) are equal length — a
  partial write that mismatched them previously `zip`-truncated and silently mis-aligned id↔spectrum.
  Mismatches now raise a clear `ValueError` instead. 3 tests (mismatched cell_ids / point arrays /
  point_kinds); round-trip + backward-compat tests unaffected. Suite→572.
- [x] **E16 · `_apply_session` decomposed. DONE** *(2026-07-09.)* Decomposed the ~460-line
  `_apply_session` into 11 self-contained sibling `_restore_*(bundle, manifest, names, path)` helpers
  (bf / landmarks / params / labels / point_list / scan / stitch / cells / gates_and_overlays / fl /
  display); `_apply_session` is now a thin orchestrator calling them in the original order. (In practice
  `_apply_session` is all Targeting restore — the panels have no separate session slices — so the
  decomposition is into logical restore steps, not literal per-panel `rehydrate(slice)`; that seam stays
  the E13 stubs.) Bodies moved VERBATIM (no re-indent — siblings live at the same indent-8 and take the
  4 shared locals as args), byte-verified by the script. **Verified end-to-end with the GUI harness:** the
  golden suite loads the real session THROUGH the decomposed `_apply_session` and every panel + the
  canvas renders byte-identically to the goldens (11 golden tests pass). Full suite 577. *Was flagged
  high-risk-blind — the harness made it verifiable.* *Depends:* E13, E6.

### Phase 5 — Concurrency correctness  *(depends: E13 for callers)*

- [x] **E9 · `qt_worker.py`. DONE** *(2026-07-09.)* Built the thin helper
  `qt_worker.run_in_thread(fn, on_done, name=)`: runs `fn()` on a daemon thread and delivers its return
  value (or the raised `Exception`) to `on_done` on the main thread via a queued signal — the
  `QObject`+`Signal(object)` result-or-exception carrier, one place. 3 async tests (result delivery,
  exception delivery, fn-off-main-thread + callback-on-main). Migrated ALL FIVE `_BfLoadSignals` users
  (BF load, FL load, FL rotate, session **save**, session **load**) to it and DELETED the hand-rolled
  `_BfLoadSignals` carrier. Each was a verified 1:1 (verbatim `_on_done`, same compute fn); the
  read/apply logic itself is unchanged (harness-covered) — only the thread wrapper moved. targeting-panel
  build test passes; suite 574→577. *(The other three carriers are deliberately NOT one-shot and keep
  their own machinery: `_NucSegSignals` has a streaming `progress` signal, `_ExBuildSignals` is embedded
  in the `_build_busy` coalescing/pending-rebuild state machine, and `_EmbedPrecompute` is a persistent,
  multi-emit signal. `run_in_thread` is the one-shot result-or-exception helper; these need more.)*
- [x] **E18 · Kill the `sync=True` spin-wait.** *(2026-07-09 — done via a **build-generation
  counter** in `explore_window.py::_build_from_band_results`, `_build_busy["gen"]`.)* Removed the
  `while _build_busy["on"] and _guard < 4000: processEvents(); time.sleep(0.005)` busy-loop (the
  re-entrancy hazard: it re-entered arbitrary slots for up to ~20 s while `art` was half-populated).
  New behavior: each build claims the next generation on start; `_apply` no-ops if a newer build has
  since claimed the generation. A sync caller arriving while an async build is mid-flight now
  **supersedes** it (bump the generation → the in-flight build's queued `_apply` becomes a no-op) and
  rebuilds **inline** — no nested event loop, no busy-wait. Race-free by construction: the stale worker
  only runs the Qt-free `_compute` on its own captured snapshot, and only `_apply` (main thread,
  generation-guarded) mutates `art`, so the two never touch shared mutable state concurrently.
  *Characterization (why the risk was lower than the roadmap feared):* the busy dialog is
  `ApplicationModal` (@1785), so a **user** cannot click Results while a build runs — the sync-during-
  async case is reachable only programmatically, making the old spin defensive code. *Verified:* full
  suite green; all 11 GUI goldens pass (the sync Results-entry path — Case A, sync build with nothing
  in flight → inline `_apply(_compute())` — renders Herb's real session identically); `test_bridges`
  `autobuild(sync=True)` still no-ops safely. **Honestly flagged:** the sync-**during**-async race
  (Case B) isn't deterministically auto-tested — the build is a deeply nested closure not isolatable
  as a unit — but the new path is strictly simpler and race-free vs. the nested-event-loop spin it
  replaces. *Note:* did NOT need E17 adoption first — the generation guard makes the callers' inline
  build safe without threading a `RamanDataset` return through them.

### Phase 6 — Analysis data model → `RamanDataset`  *(depends: E11; enables scaling + ML)*

- [~] **E17 · `RamanDataset` abstraction.** *(2026-07-08 — spec
  `docs/superpowers/specs/2026-07-08-raman-dataset-design.md`, plan
  `docs/superpowers/plans/2026-07-08-raman-dataset.md`.)* **Phase 1 DONE (additive, zero runtime
  risk):** de-risked by an exhaustive, adversarially-verified map of the `art` dict (workflow
  `e17-art-dict-map` — 12 keys exact: 9 skeleton-nullable + 3 post-build-default; created-once/
  identity-published/mutated-in-place; 4-op mapping surface only). New `src/raman/session/raman_dataset.py`:
  `RamanDataset` typed dataclass (X/wn/ids/xs/ys/area/point_spectra/gate_group/fl/fl_cid/area_label/
  built_from) with a **lossless `from_art`/`as_art`** strangler seam, typed accessors (`n_obs`/
  `n_var`), and a non-enforcing `validate()`; 7 tests incl. the full + skeleton round-trips. Nothing
  in the app uses it yet. **Phase 2 DONE:** the two Ask/Analysis continuous-variable readers
  (`_var_values` `:3460`, `_ask_variable_values` `:4138`) now read `art` through
  `RamanDataset.from_art(...)` typed accessors (`rd.ids`/`rd.area`/`rd.fl`) instead of raw `.get` —
  behaviour-preserving (a focused equivalence review confirmed identical results incl. the None case
  and fl value-identity). **Phase 4 DONE:** the live `art` is now `raman_dataset.RamanDataset()` — a
  `MutableMapping` routing the 12 keys to typed fields (`spectra`→`X`), created once + published by
  identity, `__bool__`=True, un-routed keys → `_extra`. A **3-lens adversarial review returned SAFE
  TO LAND** (routing incl. `spectra`→X, fresh-instance == old 9-key skeleton for every reader,
  identity + build-path field writes + nested mutation all verified; no whole-dict op exists in
  `src/`). Suite 478→483. **Pending (lower value):** Phase 3 (produce it at the `analysis_ingest`
  choke-point — now largely moot: `art` *is* a RamanDataset), migrate more readers to typed
  accessors, drop the now-redundant `from_art` in the P2 consumers, and enforce `validate()` + drop
  `_extra` once the 12-key contract is locked. The FL name-collision + `built_from` staleness bugs
  from the hazard register are now FIXED (see the progress log). *Risk:*
  high — the wiring phases touch every analysis consumer; the additive model is the safe foundation.

### Phase 7 — Scaling track  *(depends: E17; design now, adopt as datasets grow)*

- [ ] **Out-of-core imagery.** Replace resident `bf_img`/`labels`/masks with a chunked store
  (zarr / tiled BigTIFF + dask). Precedent: `np.memmap` stitch, `make_tile_reader` block streaming.
  4+ full-frame arrays currently co-resident ≈ 10+ GB at 30k².
- [ ] **Wire interactive segmentation onto the tiled path.** Route setup segmentation through the
  existing `segment_mosaic_iter` (returns per-cell outlines, no full int32 mask) + enable GPU.
  *Note:* downstream readers assume a full `labels` mask exists — reconcile with the lazy-rebuild.
- [ ] **Columnar spectra store.** Promote `cells.parquet` + `per_cell_spectra.npz` (already emitted)
  to the primary store: parquet/Arrow per-cell scalars + chunked **zarr** spectra cube keyed by
  `cell_id` → band projection, gate row-selection, lazy load. Replaces whole-npz loads.
- [ ] **Stop the `point_spectra` double-residency** (raw + preprocessed both held ≈ 3.2 GB each at
  50k×5×1600) — preprocess lazily/streamed; keep the picklable `RamanPreprocessor` contract.
- [ ] **Streaming / vectorized preprocessing.** Batch despike/baseline over chunks (multiprocessing
  or vectorized arPLS) — currently a per-spectrum Python loop, single core.
- [ ] **Scale the stats.** Vectorize the permutation loops (batch relabelings → matmul) or GPU;
  approximate/UMAP-only above ~50k cells (t-SNE is O(N²)).
- [ ] **Session save at scale.** Avoid full-`.tobytes()` hashing of multi-GB masks on every save
  (chunk-hash or store-by-reference).

### Phase 8 — ML track  *(depends: E17; greenfield — no supervised ML in-app today)*

- [ ] **Leakage-safe `Pipeline`.** Wrap preprocessing + model in a `sklearn.Pipeline` so
  preprocessing is fit **inside** each CV fold (today the preprocessor is fit on all cells — a
  leakage risk). Split **by batch/sample, not by cell**, and never let a cell's points straddle
  train/test.
- [ ] **Reproducibility.** Seed every stochastic step (splits, KMeans, UMAP, model) via a single run
  config; emit a run manifest linking result → inputs + preprocessing params + seed (methods grade).
- [ ] **Model + feature-set versioning + batch inference.** Extend the `joblib.dump` precedent to
  persist `(preprocessor, model, feature_spec)`; add a batch-inference entry mapping a fitted pair
  over the streamed store.
- [ ] **Bring the live/dead viability baseline in-app** as the first supervised model on
  `RamanDataset` (continuous FL-score regression per the existing research finding).

### Phase 9 — Cleanup  *(confirm-dead-then-delete; low urgency)*

- [x] **Legacy napari-canvas explorer (Regions 3–8) + the Setup/Analysis hidden modes + the legacy
  `artifacts`/`map_id` data model — DELETED.** *(2026-07-09, Herb-approved, 4 golden-verified stages.)*
  A read-only dependency-mapping workflow (4 lenses → synthesis) confirmed the Targeting→Explore→
  Results flow fully supersedes it, then a leaf-first deletion: (1) cut Setup/Analysis reachability
  (menubar actions, ModeRouter/ModeStyler entries, switches, hide wiring) + the obsolete `napari_canvas`
  GUI-golden scenario; (2) the Analysis dock-shell trio + `_analysis_windows`; (3) the ~2,100-line Setup
  UI body (base napari layers, selection/gates, spectra dock, two-band scatter dock, group overlays +
  bind_key handlers, the Segmentation-Tuning dock incl. `_do_resegment`/`_lazy_load_raman` + the
  `max_label`/`scatter_*` nonlocal cluster) + `_setup_docks` + the startup selection cascade — HOISTING
  the shared Qt/pyqtgraph imports + `_tick_font`/`_label_css` to `main()` scope first (a GUI golden
  caught a missed `QScrollArea`; a static deleted-import cross-check caught `QSpinBox`), and collapsing
  every `ctx is None` fallback arm (live Results always passes a real ctx); (4) the `artifacts`/`map_id`/
  `load_cell_artifacts` load head + `_get_analysis_data` + `--map-id` + the now-unused
  cell_data/cell_extraction/registration/json imports. `napari_explorer.py`: **5,612 → 3,401 lines
  (−2,211)**. Verified every stage: full suite 580 passed / 20 skipped + all 10 GUI goldens render
  identically; `test_targeting_docks.py` reworked from "dock modes restore the canvas" to "the four live
  central modes swap the central widget". The stale in-app Help text (documents the removed Setup UI) is
  flagged as a follow-up (a spawned task) — it is inert prose, not broken code (no `{map_id}`/`{artifacts}`
  interpolation). The `SegmentationResult` sub-item (E11-tail) is now moot — its target went with the body.
- [x] **`cell_explorer.py` (1,146 lines) — DELETED** *(2026-07-09)*, together with the 3 `_smoke_*`
  scripts that imported it (`_smoke_polish6`/`_smoke_polish_ui`/`_smoke_umap`) — 1,291 lines total. The
  old parallel matplotlib UI, confirmed dead: imported by no live module, no test, no conftest — only
  those 3 dev smoke scripts, which are themselves imported by nothing. Full suite unaffected (nothing
  collected it). Also rewrote `napari_explorer.py`'s stale "Phase 1 / replaces cell_explorer.py" module
  docstring to describe the current four-mode app. *(The 2 remaining `_smoke_*` scripts — focal_bands_ui,
  register — don't depend on cell_explorer and are left as standalone dev tooling.)*
- [x] **Unused CLIs** (`ingest.py`, `overlay.py`, `render_bands.py`) — **ISOLATED** *(2026-07-09,
  Herb-approved)*: moved `src/` → `tools/` (they're the original **offline area-scan pipeline** — parse
  WITEC map CSV → interim → band-image/overlay figures, all keyed by the old `map_id`/`data/processed/
  <map_id>` layout, superseded by the current targeted-acquisition session app; imported by no live
  module or test). Kept (not deleted) as still-runnable scientific tooling — their `sys.path` was
  repointed to `../src` and each verified with `--help` (import chain + argparse resolve from the new
  location). Chose isolate over remove per "ask before destructive steps". *Warp nuance left AS-IS:*
  `overlay.py` (now in tools/) + `register_landmarks.py`'s `do_fit_and_save` remain the only
  `warp_image_into_target_frame` callers, keeping the self-consistent `source_size=(W, H)` convention;
  NOT normalizing warp to `(H, W)` — it is a latent, harmless, self-consistent choice the live app never
  hits, and "fixing" warp in isolation would break those two callers (investigated 2026-07-08).
- [~] **`stitch_montage.py` (975)** — **NOT dead; left in place** *(2026-07-09)*. It is a LIVE dependency
  (`segment_mosaic.py`, `session_io.py`, `targeting_window.py` all import it: `imap_ordered` +
  tile-reader helpers). The "split into parse / plan / write / blend" is a *maintainability* refactor to
  do **when the file is next touched for a real change** — declined as speculative here (no concrete need,
  and rewriting 975 lines of working live code on spec is the fragile-not-robust choice).

---

## 6. Open decisions (recommended default + tradeoff)

Resolve these as you reach the relevant phase. Defaults chosen to minimize risk + new dependencies.

1. **State container** — ✓ **DECIDED 2026-07-07: stdlib `@dataclass`** (Herb). *Default: stdlib `@dataclass`* (zero dep, `asdict`/`from_dict` for
   save/restore, mutable fields preserve load-bearing in-place mutation; validation lives in a
   `sanitize()` method à la `layer_display`). Pydantic only if you want schema-version migration +
   validation in one place (cost: heavy dep in the hot path).
2. **UI architecture** — ✓ **DECIDED 2026-07-07: presenter split (pure fn + thin glue)** (Herb). *Default: the presenter split already native here* (pure fn + dumb glue).
   Lowest ceremony; don't adopt framework MVC over 15k lines of working glue.
3. **State through workers** — *Default: snapshot immutable slices on the main thread, pass into the
   worker* (already done @14976–14978); keep `AppState` separate from `RuntimeFlags`.
4. **Worker unification** — ✓ **DECIDED 2026-07-07: one `qt_worker.py` helper** (Herb).
   *Default: one `qt_worker.py` (`QThreadPool`+`QRunnable`, `Signal(object)`)*;
   `napari.thread_worker` gives free cancel/progress but couples every worker to napari internals.
5. **Session versioning** — *Default: read `schema_version` + explicit migration chain* before any
   layout change; presence-checks for additive files.
6. **Out-of-core store** — *Default: zarr for chunked arrays (imagery + spectra cube) + parquet for
   per-cell scalars* (aligns with existing `cells.parquet`); HDF5 is simpler single-file bundling but
   worse for concurrent/partial writes. Decide per-artifact.
7. **`point_spectra` double-residency** — *Default: preprocess lazily, stop retaining raw once `art`
   is built* — but gate on whether the RAW+PREPROCESSED co-primary methodology needs both resident.
8. **cellpose GPU + tiled interactive path** — *Default: wire onto `segment_mosaic_iter` + GPU*;
   reconcile downstream readers that assume a full `labels` mask.
9. **Legacy explorer + `cell_explorer.py`** — ✓ **DECIDED + DONE 2026-07-09: confirm-dead-then-delete,
   executed** (commit `e2b4973`). Confirmed dead first (imported by no live module, no test, no
   conftest — only 3 dev smoke scripts that nothing imported), then deleted outright with those scripts;
   no feature flag was needed. See §5 above for the full record. *Default: confirm-dead-then-delete*
   (feature-flag one release if uncertain).
10. **Sequencing** — ✓ **DECIDED 2026-07-07: interleave** (Herb).
    *Default: interleave* — leaf extractions + safety net first (independent of
    `_state`), then type `_state` (E11) as the gate for the class work.

---

## 7. Standards appendix (confirmed, with sources)

- **Strangler Fig pattern** — incremental modernization, one seam at a time, legacy as fallback.
  Fowler (2004); [Microsoft Azure Architecture Center](https://learn.microsoft.com/en-us/azure/architecture/patterns/strangler-fig);
  [AWS Prescriptive Guidance](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/strangler-fig.html);
  [Shopify Engineering](https://shopify.engineering/refactoring-legacy-code-strangler-fig-pattern).
- **Characterization tests + seams** — Michael Feathers, *Working Effectively with Legacy Code*
  ([summary](https://understandlegacycode.com/blog/key-points-of-working-effectively-with-legacy-code/)).
- **MVP/MVVM for Qt** — Presenter holds no Qt ref → testable logic
  ([PyQt MVP](https://medium.com/@mark_huber/a-clean-architecture-for-a-pyqt-gui-using-the-mvp-pattern-78ecbc8321c0)).
- **Zarr vs HDF5, xarray + dask** — chunked/parallel/out-of-core large arrays
  ([xarray/dask](https://docs.xarray.dev/en/stable/user-guide/dask.html);
  [Zarr](https://www.earthmover.io/blog/what-is-zarr);
  [I/O comparison, arXiv 2207.09503](https://arxiv.org/pdf/2207.09503)).
- **AnnData / scanpy / scverse** — observations×features + layers + backed (out-of-core) mode +
  h5ad/zarr; the domain-standard model for cell×feature analysis
  ([anndata](https://anndata.scverse.org/en/stable/);
  [Scanpy, Genome Biology 2018](https://genomebiology.biomedcentral.com/articles/10.1186/s13059-017-1382-0)).
- **scikit-learn Pipeline & common pitfalls** — split-before-preprocess, no leakage, seed everything
  ([sklearn](https://scikit-learn.org/stable/common_pitfalls.html)).
- **dataclasses vs pydantic** — dataclasses at core, pydantic at edges
  ([discussion](https://news.ycombinator.com/item?id=40861397)).
- **pytest-qt** — headless Qt testing with `qtbot` ([docs](https://pytest-qt.readthedocs.io/en/latest/intro.html)).

---

## 8. Progress log (append-only — newest first)

- 2026-07-09 — **Phase 9 (cont.) — isolated the 3 unused area-scan CLIs to `tools/`; left the live
  `stitch_montage.py` alone.** `ingest.py`/`overlay.py`/`render_bands.py` are the original offline
  area-scan figure pipeline (map_id-keyed, superseded by the session app, imported by nothing) — moved
  `src/`→`tools/` with `sys.path` repointed to `../src`, each `--help`-verified; kept as runnable tooling
  rather than deleted (ask-before-destructive). Warp `(W,H)` convention left as-is (self-consistent,
  live app never calls warp). `stitch_montage.py` is a LIVE import (segment_mosaic/session_io/
  targeting_window) — not dead; its "split once touched" refactor declined as speculative. This closes
  the actionable Phase-9 dead-code items; remaining Phase-9 is documentation (the Help rewrite, spawned).

- 2026-07-09 — **Phase 9 (partial) — DELETED the Setup/Analysis hidden modes + the entire legacy
  napari-canvas Setup UI body + the `artifacts`/`map_id` data model (−2,211 lines).** Herb approved
  removing the dead code under the hidden tabs ("if you delete code current features depend on, replace
  with a cleaner fix"). De-risked by a 4-lens dependency-mapping workflow (→ synthesis into a leaf-first
  plan) + a re-segment-liveness probe (confirmed live cellpose segmentation survives in
  `targeting_window.py::_on_segment_mosaic`, so the deleted dock's re-segment is not a capability loss —
  only unreachable extras like watershed / BF+DAPI cellpose / the post-acquisition Raman-relink that
  contradicts the current data-integrity model go away). Executed in 4 golden-verified stages (commits
  e88bbb1 / e5910f0 / 24eb25a / this): reachability → Analysis dock shell → the ~2,100-line Setup body
  (imports hoisted first; `ctx is None` arms collapsed) → the artifacts load head. The GUI goldens are
  the launch-verification net (they run `main()` in a subprocess), and they earned their keep — caught a
  missed `QScrollArea` hoist; a static deleted-import cross-check caught `QSpinBox`. Also removed the
  obsolete `napari_canvas` golden scenario (it reached the bare canvas via the deleted Setup mode) and
  reworked `test_targeting_docks.py`. Suite 580 passed / 20 skipped throughout; 10 GUI goldens green;
  zero residual code refs to any deleted name. Stale in-app Help prose flagged as a follow-up (spawned
  task) — inert text, not broken code. See the Phase-9 checkbox for the full inventory.

- 2026-07-09 — **Adversarial review of E11-tail + E18 (5-lens fan-out → 3-vote refutation panel).**
  Multi-agent review workflow over both changes: 5 independent finder lenses (E18 async-correctness,
  E18 concurrency/data-race, E11 routing-semantics across all of `src/`, E11 mosaic-default/session
  round-trip, tests+claim-accuracy), each raw finding then judged by a 3-vote refute-by-default panel
  (majority-real to survive). **4 of 5 lenses found zero defects** — the async-supersede's generation
  guard, the "race-free by construction" claim, the ~90-site routing semantic shifts (KeyError→None /
  always-present / setdefault / iteration), and the `default_factory=list` + zip round-trip were all
  probed and refuted. **One minor docs-only finding survived (3/3):** the `AppState` class docstring's
  fall-through example list still named `mosaic_cells`/"image arrays" as `_extra` keys after routing
  moved them — fixed (swapped to genuinely-unrouted `fl`/`stitch`/`landmarks`/`view_*` examples). This
  closes the E1–E18 core refactor backbone with an independent-verification capstone.

- 2026-07-09 — **E18 — killed the `sync=True` `processEvents` spin-wait (build-generation
  supersede).** The roadmap's "sharpest re-entrancy hazard": `_build_from_band_results(sync=True)`, when
  an async build was mid-flight, pumped `QApplication.processEvents()` + `time.sleep(0.005)` up to 4000×
  (~20 s ceiling) waiting for the in-flight build's queued `_apply` to fire — re-entering arbitrary
  slots while `art` was half-populated, and returning with possibly-stale `art` if the worker never
  delivered. Replaced with a monotonic build generation (`_build_busy["gen"]`): each build claims the
  next generation on start; `_apply` returns immediately (no-op) if a newer build has since claimed the
  generation. A sync caller arriving during an async build now **supersedes** it and rebuilds **inline**
  — the stale worker's queued `_apply` sees the bumped generation and does nothing. This is race-free by
  construction: the stale worker only runs the Qt-free `_compute` on its own captured snapshot, and only
  `_apply` (main thread, generation-guarded) mutates `art`. Characterization first flagged that the busy
  dialog is `ApplicationModal`, so the sync-during-async case was never user-reachable (only
  programmatic) — the spin was defensive code, which lowered the change's real-world risk. Verified: full
  suite green; all 11 GUI goldens pass (the sync Results-entry path renders Herb's real session
  identically); `test_bridges` `autobuild(sync=True)` still safe. Honest gap: the sync-during-async race
  itself (Case B) isn't deterministically auto-tested — the build is a nested closure, not unit-
  isolatable — but the new path has no nested event loop to re-enter, so it is strictly simpler to
  reason about than the spin it replaces. This clears the last high-risk core refactor item.

- 2026-07-09 — **E11-tail — `ImageState` + `SegmentationState` typed holders + routing (the safe,
  harness-verified half).** The last E11 leaf, and the highest-fan-in one (`bf_img` ~40 sites,
  `mosaic_cells` ~50). Split it by verifiability and did the verifiable half now: two runtime-only
  dataclasses — `ImageState` (bf_img/bf_path/bf_orig_name/bf_base_levels/um_per_px) and
  `SegmentationState` (labels/mosaic_cells/nucleus_mask/nucleus_manual_mask/nucleus_cell_status) —
  wired into the `AppState` `MutableMapping` shim's routing table so all ~90 legacy `_state[...]`
  accesses read/write the typed fields unchanged. These carry no serialization (the BF + label arrays
  round-trip through the session **zip binary**, not the JSON manifest), so unlike Display/FL/Analysis
  they have no to/from_dict. The one non-transparency of routing — a routed key is *always present*, so
  `setdefault` returns the field rather than inserting — bit the manual-cell-draw site
  (`_state.setdefault("mosaic_cells", [])` then append); fixed by giving `mosaic_cells`
  `default_factory=list`. Pre-verified safe by grep: **no** `"…" in _state` membership guards, **no**
  `del`/`pop`, and **no** `mosaic_cells is None` checks that the KeyError→None / None→[] shifts would
  flip. app_state tests 29→31 (added image/seg both-ways routing + the in-place mutation-identity
  contract); the two existing tests that used `bf_img` as their *extra-key* example switched to a
  genuine glue key (`landmarks`), since `bf_img` is now routed and non-deletable. Full suite 578→580,
  21 skipped; **all 11 GUI goldens still pass** — the interaction golden loads Herb's real
  `Save_Session_21` and renders the BF mosaic + segmented cells through the routed path byte-identically,
  so the ~90-site read path is verified against real data, not just unit-tested. **Deliberately NOT
  done — the `SegmentationResult` object** for the `_do_resegment` `nonlocal` cluster: it's the one
  piece the GUI harness genuinely can't exercise (interactive re-segment + cellpose = the impractical
  P5 golden), flagged as the honest remainder rather than done blind.

- 2026-07-09 — **E14 AppShell slice — `ModeStyler` + `toggle_hidden_menus` + `ModeRouter`
  (`src/raman/app/app_shell.py`).** Built the mode layer on top of the tested `CentralWidgetSwapper`, in
  risk-tiered order. First the two pure, offscreen-testable pieces the swap map flagged as cheap wins:
  `ModeStyler` (the active-mode menubar marker, now a data-driven name→action loop instead of 6
  hardcoded `setText` ternaries) and `toggle_hidden_menus` (the legacy-menu escape hatch). Both proven
  behaviourally identical to the originals by an exhaustive equivalence check (ModeStyler across all 8
  active values × 6 labels; toggle across both start states). Then `ModeRouter` — a name→enter dispatch
  registry that owns the swapper + styler and tracks the `current` mode. Deliberately NOT a generic
  step-ordering router: the six `_switch_to_*` have genuinely different sequences (Analysis's lazy
  dock+`raise_`, Explore's `autobuild` *after* styling, Results' reuse-token cache), so forcing one
  template would silently reorder coupled live-viewer operations I can't GUI-verify. Instead each mode's
  `enter` is the *verbatim* closure, and the router just looks it up, calls it, and records `current` —
  behaviour-identical to a direct call. Wired every dispatch entry point (6 menubar actions, the
  `_safe_open_*` wrappers, the startup landing, load-session) through `switch(name)`, registering the
  CORE `_switch_to_*` (never the `_safe_open_*` wrappers, which call `switch` and would recurse).
  Verified: 10 offscreen tests + an adversarial review (every `switch(name)` matches a `register(name)`;
  no recursion; no use-before-construction; no dropped try/except; no bypassed callers) + the equivalence
  checks. Suite 530→540. Deferred: folding each `_switch_to_*` body into a declarative Mode spec — that
  reorders coupled dock/hook operations and needs interactive verification, so it sits on top of this
  centralized dispatch rather than being forced now.
- 2026-07-09 — **E14 FOUNDATION — `CentralWidgetSwapper` harness (built harness-first, per Herb).**
  Before starting E14, Herb asked for "a small harness around the swap logic first" — because the central
  swap machinery (`_stash`/`_show_central_override`/`_restore_napari_central` + `_central_swap` +
  `_swap_holder`) is the one part of the mode layer that manipulates the live napari `QMainWindow`
  central widget and so can't be offscreen-verified the way the E13 panels were. Approach: (1) an
  exhaustive mapping workflow (4 parallel agents — primitives, every caller, mode-layer, adversarial
  hazards — + synthesis) produced a characterization spec of every branch (first-override capture,
  override→override swap, the `cur is widget` fast-path, restore active/inactive, null-napari), 12
  invariants, and 16 hazards. (2) Lifted the four closures verbatim into `CentralWidgetSwapper`
  (`src/raman/app/central_swapper.py`), taking the `QMainWindow` as a constructor dep — the only change needed to
  make it offscreen-testable. (3) Wrote an 18-case offscreen characterization suite driven by the map.
  (4) **Mutation-tested the harness**: injected each top extraction-risk bug (capture-once dropped,
  `setParent(None)` ghost bug, visible-before-place reorder, restore-guard dropped) and confirmed the
  suite goes red. The reorder initially slipped past — Qt's "reparent hides the widget" side effect isn't
  observable offscreen in this build — so added TC18 pinning the setCentralWidget→setVisible call ORDER
  directly; now every mutation is caught. Behaviour proven identical to the closures by a code-normalized
  diff vs `git HEAD` (only docstrings differ). main() now delegates to the class via thin
  `_show_central_override`/`_restore_napari_central`. Suite 512→530. This is the tested core E14's
  ModeRouter will build on; the orchestration layer (declarative Mode registry, data-driven
  active-style, post-show hooks, reuse-token cache) is still to do.
- 2026-07-09 — **E13 COMPLETE — Stage D (`TargetingWindow`) DONE (blind).** Extracted the last and
  largest builder, `_open_targeting_setup_window` (~7800 lines, 213 nested functions + 3 nested classes),
  into `src/raman/targeting/targeting_window.py` with the same verbatim-body + symtable-preamble transform as Stage C.
  `symtable.get_frees()` gave exactly 12 captures, all read-only, so a byte-for-byte diff vs `git HEAD`
  confirms the ~7800 lines are unchanged apart from the 12-line preamble. The one wrinkle: 3 captures are
  Results-mode helpers `main()` defines *after* this function, so the controller is constructed lower in
  `main()` (once they exist) and the delegator up top closes over it via late binding (the first call is
  the startup switch, far below the construction). Verified: capture proof + byte-diff + `py_compile` + a
  3-test offscreen smoke suite that builds the *whole* Targeting Setup panel offscreen from an empty
  AppState and checks singleton reuse + the registry-binding guard; suite 509→512.
  **E13 is now done: all four window builders are out of `main()`.** `napari_explorer.py` went from
  ~16,000 to **5,677 lines**; the 10,338 extracted lines live in `analysis_panel.py` (82),
  `results_window.py` (345), `explore_window.py` (2,066), `targeting_window.py` (7,845). Next up in the
  roadmap: E14 (`AppShell`/`ModeRouter`), which now has clean controller objects to hold.
- 2026-07-09 — **E13 Stage C (`ExploreWindow`) DONE (blind).** Extracted `_open_explore_window`
  (~2000 lines) into `src/raman/app/explore_window.py`. At this size, flattening the inner functions into methods
  (the Stage-A/B approach) would mean thousands of `self.`-prefix edits across **86 nested closures + a
  nested `_ExBuildSignals` QObject** — too error-prone. Used a safer transform instead: move the body
  **verbatim** (closures stay nested) and change only the capture surface. `symtable.get_frees()` gave
  the authoritative capture set — exactly 8 vars, all read-only in scope — so `open()` opens with an
  8-line capture-binding preamble (`cfg = self._cfg`, …) and the ~2000 lines below are unchanged. This
  made correctness *mechanically provable*: a byte-for-byte diff of the moved body against `git HEAD`
  shows it identical apart from the preamble, and `symtable` guarantees no capture is missing (a missing
  one would be a runtime `NameError`). The `_explore_windows` singleton is now instance-owned (nothing
  else in `main()` used it); `_explore_ops` stays the same dict backing the `ExploreDataSource` bridge, so
  its in-place wiring (`_explore_ops["set_selection"] = …`) is preserved. Verified: capture proof +
  byte-diff + `py_compile` + a 3-test offscreen smoke suite (real shell build offscreen, singleton reuse,
  in-place `_explore_ops` mutation); suite 506→509. Given the null-transform proof, no separate
  adversarial-review pass was needed (there is nothing in the moved body to diverge). Thin
  `_open_explore_window` delegator keeps all three call sites unchanged. Last builder: the ~7800-line
  `_open_targeting_setup_window` (incremental cluster extraction).
- 2026-07-09 — **E13 Stage B (`ResultsWindow`) DONE (blind).** Extracted `_open_results_window`
  (293 lines) into a top-level `ResultsWindow` controller (`src/raman/analysis/results_window.py`) via the Stage-A
  recipe. Seven `main()`-captures injected explicitly — including the two the dependency-map flagged as
  easy-to-miss: `_apply_selection_to_scatter` (buried inside the `_refresh` closure) and
  `_results_embcache_path`, both passed as callables per the recipe. `_results_windows`/`_results_state`
  are shared BY REFERENCE with the sibling `_populate_results_panel`/`_switch_to_results` (which stay in
  `main()` because they touch the napari canvas), so the class mutates them in place; the `_reveal_results`
  bound method is still published into `_targeting_shared["reapply_results_orient"]` for the show-time
  reveal hand-off. Key risk vs Stage A: this window has *runtime* handlers (`_redraw_bf`/`_refresh`/
  `_on_bf_click`) whose captured-local→`self._`-attr rewrites a build-only test can't catch — so the
  8-test offscreen smoke suite **invokes those handlers directly** (scipy membrane-outline branch,
  scatter re-style + selection mirroring, click toggle) and asserts behaviour. Verified three ways:
  suite 498→506 green; independent adversarial review (structure + stale-alias grep = clean); and a
  normalized line-diff against `git HEAD` confirming every original code line survives (the only
  "unmatched" lines are the seven function-local imports hoisted to module level). `main()` keeps a thin
  `_open_results_window` delegator so all call sites are unchanged. Next builder: `_open_explore_window`.
- 2026-07-09 — **E13 window-builders→classes — Stage A (`AnalysisPanel`) DONE (blind).** Started the
  final big decomposition, per Herb (finish the app refactor; blind OK). Established the safe per-builder
  recipe: dependency-map workflow → extract to a TOP-LEVEL class with explicit deps (missed capture =
  loud NameError) → offscreen headless smoke test (pure-Qt panels build without the napari GL canvas
  that skips the dock tests) → adversarial review → thin `main()` delegator (call sites unchanged).
  Extracted `_make_analysis_panel` (380 lines) → `src/raman/analysis/analysis_panel.py::AnalysisPanel`; the 4 per-tab
  builders stay closures injected as callables (deep captures untouched), `results_tab_state` shared
  by reference, `rehydrate()` E16 stub. 6 smoke tests; review = faithful/behaviour-preserving; suite
  492→498. Next: results/explore/targeting builders, same recipe (targeting cluster-by-cluster).
- 2026-07-08 — **E8 blank/band-plan — export blank-target core extracted; E8 done.** Reframed like E7:
  the numerics are already in sibling modules (focal_bands/blank_ids/targeting/registration), so
  `_compute_band_plan`/`_auto_pick_blanks` are irreducible Qt/state glue. Extracted the one genuine
  pure core — `targeting.build_blank_targets` (the export blank-target definition) — with the closure
  now a thin `_state` wrapper. 4 golden tests; behaviour-preserving; suite 488→492. **Phase-1 leaf
  track is now COMPLETE** (E1/E1b/E3/E4/E7/E8) — the safely-blind-extractable pure logic is all in
  modules. Further `main()` decomposition = E13 (builders→classes), which needs GUI verification.
- 2026-07-08 — **E12 typed bridge interfaces — Phase 2 (consumer migration) DONE; E12 complete.** All
  bridge-dict consumer reads migrated onto the typed facades: every `_explore_ops.get(name, …)()`
  (22 data-op + 5 autobuild + set_selection) → `_explore_source.*`; ~32 `_targeting_shared.get("state")`
  → `_targeting_bridge.state`; the `show_nucleus_points`/`export_targets` immediate callbacks too.
  Facade `get_art()` returns None (== the old lambda) so the migration is strictly 1:1; the deferred
  `reapply_*` orient callbacks stay on the dict (they pass the callback object to `QTimer.singleShot`,
  a non-immediate pattern). The dicts are now just the internal registry the facades wrap. A 3-lens
  adversarial review returned SAFE TO LAND (all sites 1:1; `.state` identity+value preserved; command
  guards/try-except preserved; the inert `band_means` `(None,None)` note). Suite 488, unchanged.
  E12 marked done as the consumer interface; constructor-injection into the builders is E13's job.
- 2026-07-08 — **E12 typed bridge interfaces — Phase 1 (additive facades) DONE.** Grounded in an
  adversarially-verified map of both bridge dicts (`e12-bridge-map`: 7 `_explore_ops` ops registered
  atomically, `_targeting_shared` = identity-shared AppState + 5 optional callbacks; neither
  reassigned; the get_art None-sinks already neutralized by E17 P4). New `src/raman/app/bridges.py` —
  `ExploreDataSource` + `TargetingBridge` facades wrapping the live dicts, centralizing each op's
  correct fallback (`get_art` → empty RamanDataset never None; commands no-op; `.state` by identity).
  Constructed at `napari_explorer.py` ~:5221, unused so far (additive → zero runtime risk). 5 tests;
  suite 483→488. Consumer migration (~78 sites) + E13 wiring are the follow-on phases.
- 2026-07-08 — **E17 RamanDataset — Phase 4 (art IS a RamanDataset) DONE.** The single highest-risk
  change of the session, done without GUI verify (Herb authorized). Extended `RamanDataset` to a
  `collections.abc.MutableMapping` routing the 12 art keys to typed fields (`spectra`→`X`), with a
  permissive `_extra` for un-routed keys and `__bool__`=True; the live `art` skeleton
  (`napari_explorer.py` ~:13585) is now `RamanDataset()`, created once + published by identity as
  before. Pre-verified there is NO `isinstance(art, dict)` / `dict(art)` / serialization of art (safer
  than the `_state` shim). 5 MutableMapping tests (routing both ways, skeleton presence, truthiness,
  `_extra` fallthrough) + the Phase-1 round-trips still green; suite 478→483. A **3-lens adversarial
  review returned SAFE TO LAND** — routing incl. `spectra`→X symmetric, fresh instance reads
  identically to the old 9-key skeleton, identity + all build-path field writes + nested mutation
  clean, and (grep-confirmed) no whole-dict op exists in `src/`. The `art` god-object is now typed at
  runtime — the `_state`→AppState analog for the analysis side.
- 2026-07-08 — **Two `art`-map-surfaced data-integrity bugs FIXED.** (1) **FL channel name-collision
  → silent data loss:** `art["fl"]`/`art["fl_cid"]` were name-keyed, so two channels sharing a display
  name dropped one channel's readouts from analysis. New pure `fl_channels.unique_channel_names` makes
  display keys unique (suffix duplicates); both build paths use it → no channel lost; gates stay
  cid-keyed. (2) **`built_from` staleness:** the cells-mode cache token (`cells:<count>:<cids>`) missed
  which cells + readout values → stale Explore/Results panel on a cell swap/re-exclude/readout
  recompute. New pure `fl_channels.cells_content_token` content-hashes id + FL readouts; setter
  (`_build_cells`) + comparer (`_maybe_autobuild`) both use it over the identically-derived non-
  excluded cells list (symmetric — no infinite/never rebuild). 6 tests; adversarial review confirmed
  the no-collision + symmetry guarantees; suite 472→478 passed, 10 skipped. Notebook entry added
  (behaviour-CHANGING, scientific-data-affecting). Deferred from the E17 hazard register; the deeper
  cid-keying of the analysis layer stays for E17 Phase 4.
- 2026-07-08 — **E17 RamanDataset — Phase 1 (additive typed art model) DONE.** First structural step
  of the high-risk track (Herb authorized doing it without GUI verify). De-risked by an exhaustive,
  adversarially-verified `art`-dict map (workflow `e17-art-dict-map`: 12 keys exact, identity-
  published/in-place, 4-op surface, critique verdict "complete enough for a lossless as_art"). New
  `src/raman/session/raman_dataset.py` — `RamanDataset` typed dataclass + lossless `from_art`/`as_art` seam + typed
  accessors + non-enforcing `validate()`; 7 tests (full + skeleton round-trips, verbatim built_from,
  no-array-copy, validate flags misalignment). Additive — unused by the app → zero runtime risk;
  suite 465→472 passed, 10 skipped. Behaviour-preserving (fl name-keyed, validate not enforced); the
  latent-bug fixes it surfaced (fl name-collision, built_from staleness) are deferred behaviour-
  changes with their own specs. Wiring Phases 2–4 pending, each with adversarial review.
- 2026-07-08 — **E7 reclassified to dead-code deletion.** The array-producing render functions the
  milestone meant to extract (`_build_coverage_rgba`/`_build_nucleus_rgba`/`_nucleus_contour_xy`) are
  DEAD — zero call sites across all `src/` (rendering moved to vector `QPainterPath` + `cell_fill.py`).
  Deleted the 3 dead functions (~77 lines, monolith-shrinking) + fixed 2 stale comments; suite
  unchanged (uncalled → nothing broke). P3 rendering golden is moot. Confirm-dead-then-delete done
  early because these were trivially confirmable (unlike the legacy explorer, still Phase 9).
- 2026-07-08 — **P2 analysis_ingest golden DONE (mostly pre-covered).** Found the field-level
  frozen-art pinning already present across `test_analysis_ingest.py` (13 tests) + `test_group_stats`
  / `test_ask_summary`; added the one missing piece — an end-to-end `build_art_from_merged` →
  `group_stats.permutation_test` handoff test on a 6-cell live/dead fixture (observed delta reproduces
  the injected bump, seed-deterministic). Additive; suite 464→465 passed, 10 skipped.
- 2026-07-08 — **E1b point-in-polygon audit + export hull-filter dedup DONE.** Investigation reframed
  the milestone: `cells_in_polygon` already existed + unified the region gate (named goal pre-done);
  the audit's "3 sites" are legacy-explorer (Phase 9). The real live duplication was the export
  hull-filter (`:8189`/`:11890`, identical), extracted to `landmarks.cells_inside_hull` and both
  copies replaced with guards kept (byte-identical control flow). Behaviour-preserving — golden
  behaviour-lock + a focused adversarial review confirmed the exported cell set is unchanged (this is
  export-critical and un-GUI-verified, so the review stood in for a human check). Semantically
  different p-in-p uses (scatter-ROI gate, click hit-tests, diagnostic) left alone. Suite 460→464
  passed, 10 skipped; one commit per task. Marked `[x]` (behaviour-preserving, no GUI behaviour to
  verify).
- 2026-07-08 — **E4 results_snapshot.py extraction — headless-DONE, awaiting launch-verify.** Second
  Phase-1 leaf this run. `_compute_results_snapshot`'s pure core (finite filter → PCA → KMeans(3) →
  snap dict) + `_results_snapshot_csv` extracted verbatim to `src/raman/analysis/results_snapshot.py`; the closure
  keeps the Qt/bridge preamble (open Explore, autobuild, gather art/band_means/groups) and delegates.
  Only the session-save path calls it. 7 tests; suite 453→460 passed, 10 skipped; commit per task.
  Launch-verify batches with the shim. *(Characterized an n=2 PCA-clamp edge quirk — preserved, not
  fixed; the save path swallows it gracefully.)*
- 2026-07-08 — **E3 embedding_cache.py extraction — headless-DONE, awaiting launch-verify.** First
  Phase-1 leaf after the E11 shim. Subagent-mapped the region (found the fns live in `main()`, not
  `_make_analysis_panel`; 3 are trivially pure, 2 need path+lock as params, the rest are Qt/thread).
  New `src/raman/analysis/embedding_cache.py` (fingerprint/cache_key/params/fit + disk load/save); closure delegates
  via thin wrappers keeping `_embedding_cache_path` + the shared lock; 3 pure fns aliased so call
  sites are untouched. Behaviour-preserving (verbatim copy; same key format/fingerprint/merge/
  float32/seed). 7 tests; suite 446→453 passed, 10 skipped; one commit per task. Launch-verify batches
  with the shim.
- 2026-07-08 — **P1 µm↔pixel inverse extraction + dedup DONE.** Phase-0 safety-net item, done after
  the E11 shim as independent headless work (touches `registration.py` + two `napari_explorer.py`
  closures only — no dependency on the still-unverified shim). Extracted the stage-µm→pixel inverse
  (identically reimplemented at the two `_um_to_xy` closures) into one pure
  `registration.apply_inverse_similarity`, reusing `_apply_flip` so mirror uses a single `(H, W)`
  convention shared with the forward `apply_similarity`. Golden-tested as the exact inverse (both
  directions, all flip/rot cases) + behaviour-locked vs the old closure formula. Behaviour-preserving
  dedup; suite 443→446 passed, 10 skipped; commit per task + notebook entry. Left the separate
  `warp_image_into_target_frame` `(W, H)` transposition untouched (flagged, own task).
- 2026-07-08 — **E11 dict-view shim (the keystone) — headless-DONE, awaiting launch-verify.** Spec
  `docs/superpowers/specs/2026-07-08-typed-appstate-shim-design.md`, plan
  `docs/superpowers/plans/2026-07-08-typed-appstate-shim.md`. De-risked (as the FL sweep taught) by a
  **746-site discovery workflow** (12 agents + a completeness critic) that proved the whole-`_state`
  mapping surface is *closed* — only `[]`/`.get`/`setdefault`/truthiness/`isinstance(dict)`, no
  iterate/keys/items/update/copy/pop/del/`==`/`dict()`/`**` — one construction site (`:5387`), **no
  rebind** (mutate-in-place holds), one identity-preserving bridge publish (`:5413`), and the exact,
  *asymmetric* band-cache invalidations (`band_field`=None once at `:8395`; `band_fill_rgba`=None 4×).
  **Design call:** `AppState(collections.abc.MutableMapping)` with typed sub-objects + a permissive
  `_extra` — chosen over a `dict` subclass because a dict subclass that routes keys away hits
  CPython's `dict.get`/`setdefault` C-level bypass and would silently orphan the
  `setdefault("ask_results",…).append` path; MutableMapping's mixins route through our methods with
  no bypass, at the cost of one explicit `isinstance→MutableMapping` widen (`:14849`) + `__bool__`.
  **Shim A+B** (pure, additive): `invalidate(fill_only=)` (asymmetry) + `AppState` shim routing the 8
  AnalysisState keys; `test_app_state.py` 20→29. **Shim C+D** (app wiring): `_state` built via
  `AppState.from_runtime(...)`, published by identity; the 5 invalidations routed through
  `invalidate()`. A **4-lens adversarial review** of the C+D diff (serialization round-trip /
  bridge+cross-window aliasing / invalidation asymmetry / shim faithfulness) returned **zero
  findings, SAFE TO LAUNCH**. Suite 434→443 passed, 10 skipped; one commit per step (docs / A+B /
  C+D). Glue stays untyped in `_extra` (no `RuntimeFlags` extraction — deferred). DisplayState/FL/
  image/seg runtime routing = clean follow-ons. **Launch-verify pending (Herb): band overlay
  re-tint on select/export/recompute; FL combine-export toggle; Explore cross-window reads.**
- 2026-07-08 — **FL channel stable-identity refactor — Phases 1 & 2 DONE (headless).** Follow-up to
  the E11-slice-2 launch-verify finding (gates keyed by the mutable channel name orphan on rename).
  Spec `docs/superpowers/specs/2026-07-08-fl-channel-stable-id-design.md`, plan
  `docs/superpowers/plans/2026-07-08-fl-channel-stable-id.md`. De-risked by a 74-site discovery
  workflow + adversarial critic (caught 5 silent-data-corruption traps → folded into the design:
  canonical STRING id, module-stays-id-internal, channel_names persisted independently, schema read,
  FL-stack-replacement guard). **P1** (`fl_channels.cid` + `migrate_fl_identity`, key-agnostic
  invariant locked by tests). **P2** (runtime flip: readouts + gates keyed by cid; both gate writers
  + all readers; 3 export consumers translate cid→name labels after cap; art stays name-keyed +
  `art["fl_cid"]` map + combo itemData; gate-clear on new FL). A second adversarial review of the P2
  diff confirmed a HIGH regression (old session + recompute → stale-value read) → **Phase-3 restore
  migration pulled forward** (idempotent `migrate_fl_identity` on restored readouts + gates), and a
  slice-2 `sanitize_gates` `limit`-drop regression fixed. Suite 427 passed, 10 skipped; one commit
  per phase. **Launch-verified 2026-07-08** (Herb: fresh-session rename robustness + real old-session
  open/recompute → gate re-associates). Remaining (deferred, optional hardening): Phase-3 schema-read
  gate + FLState.channel_names persistence; Phase 4 rename handler; pre-existing Finding 2 (pointlist
  mosaic export uncapped — Herb's intent call, tracked as a task).
- 2026-07-07 — **E11 slice 2 (FLState) — model + serialization DONE.** Sub-plan
  `docs/superpowers/plans/2026-07-07-typed-appstate-fl.md`. Task A (additive, zero-risk): `FLState`
  dataclass + module-level `sanitize_gates` (the nested `{ch:{thresholds,groups}}` shape) +
  `FLState.new_state_dict()` factory + `AppState.fl`; `test_app_state.py` 5→12, green. Task B
  (serialization boundary): built one typed `FLState.to_dict()` on save and drove **both** FL
  on-disk surfaces from it — the fl manifest (`rot % 4` + `channel_names`) and the `fl_gates.json`
  key (sanitized gates); restore rebuilds `rot`/`channel_names`/`orig_name` via `FLState.from_dict`
  and sanitizes restored gates. The `{stack:None,rot:0,channels:[]}` default literal duplicated at
  napari_explorer.py:7540/11303/11386 now comes from `FLState.new_state_dict()` (the skeptic's
  P1 default-drift item, closed). Behaviour-preserving on well-formed data (gate types already match
  the sanitizer). Suite 419 passed, 10 skipped; commit per task. **Expert call:** dict-view shim
  DEFERRED as for DisplayState (revisit on a high-fan-in concern). **Awaiting a launch-verify:** load
  BF+FL, name a channel + set a gate + rotate FL, Save Session, reopen → confirm all restore.
- 2026-07-07 — **E11 slice 1 (DisplayState) — model + serialization DONE.** Task B routed the
  display save/restore scalars through `DisplayState` (suite 412 passed, 10 skipped). **Awaiting a
  launch-verify** (save with flips/rotation/bg-subtract → reopen). **Expert decision:** deferred the
  full dict-view shim (Task C) — replacing the core `_state` object for 6 trivial keys is high-risk /
  low-reward; revisit the shim vs. typed-accessor approach when migrating an entangled concern
  (FLState next). Pattern proven on the safe leaf.
- 2026-07-07 — **E11 started (keystone) — sub-plan written + slice 1A done.** Sub-plan for the
  DisplayState concern at `docs/superpowers/plans/2026-07-07-typed-appstate-display.md` (3 tasks:
  A define type / B serialization / C dict-view shim). **Task A done:** `app_state.py` with
  `DisplayState` (layer_display, scale_bar, view_flip_h/v, view_rot, subtract_background) +
  `AppState` skeleton, `test_app_state.py` (5) green. Additive/pure — no launch needed. Task B
  (route session save/restore through DisplayState) is the next step and is behaviour-touching →
  needs a Herb launch-verify (set flips/rotation/bg-subtract, save, reopen, confirm).
- 2026-07-07 — **E10 done.** `app_logging.py` shared logger (additive). suite +5.
- 2026-07-07 — **E1 DONE (GUI-confirmed).** crash-logging cluster extracted → `crash_logging.py`;
  a real app open/close logged a paired `session start` + `session end (clean)` to logs/crash.log
  after the extraction → behaviour-preserving verified live. First structural cut into the monolith
  complete. Next structural step: E10 (logging infra) → then E11 (typed `AppState`, the keystone).
- 2026-07-07 — **Phase 0 safety-net (coverage-first track) COMPLETE; checkpoint.** 6 milestones this
  run: E2 (tooling) + characterization tests for bands, preprocess, registration, raman_io,
  segment_mosaic (56 new tests; suite 341→397 passed, 10 skipped, always green, one commit each).
  **Next = structural extraction (E1+), which modifies `main()`'s startup/structure and can only be
  fully verified by LAUNCHING the app (needs an OpenGL display the headless suite lacks).** Finding
  for E1: the numba/`QT_API`/UTF-8/timing setup at the top of `napari_explorer.py` (lines ~27–95) is
  order-sensitive and must NOT move; only the self-contained crash-logging cluster (`_CRASH_FH` +
  `_crash_log_write`/`_wrap_excepthook`/`_install_crash_logging`, ~117–188) is safely relocatable
  (→ `crash_logging.py`), verified via `import napari_explorer` + a unit test. Begin structural work
  with a GUI-launch verification loop.

- 2026-07-07 — **Coverage-first leaf track COMPLETE.** `test_registration.py` (12), `test_raman_io.py`
  (10), `test_segment_mosaic.py` (11) added (drafted in parallel by subagents, each verified against
  the real module + reviewed). Suite now ~391 passed, 10 skipped. **Deferred issue found:**
  `registration.warp_image_into_target_frame` unpacks `source_size` as `W, H` while the rest of the
  module uses `H, W` — a latent transposition that only affects non-square images with a mirror flip.
  Characterized-with-NOTE (test locks current behaviour); fix separately after confirming the warp
  path's live callers (it may be legacy).
- 2026-07-07 — **`test_bands.py` done** (coverage-first leaf). 7 characterization tests pin
  `band_integral` (the #1 audit-flagged behaviour). Additive/pure → suite now 348 passed, 10 skipped.
- 2026-07-07 — **`test_preprocess.py` done** — 17 tests pin the preprocessing transform.
- 2026-07-07 — **E2 done.** Added `pytest.ini` + `src/conftest.py` (centralized sys.path + headless
  Qt). Suite unchanged: 341 passed, 10 skipped. Coverage opt-in. First Phase-0 milestone complete.
- 2026-07-07 — Open decisions resolved (Herb): #1 state = stdlib `@dataclass`; #2 UI = presenter
  split (pure fn + thin glue); #4 workers = one `qt_worker.py` helper; #10 sequencing = interleave
  (leaves + safety net first, then type `_state`). The six downstream decisions (#3, #5–#9) stay
  defaulted and are decided when their phase is reached.
- 2026-07-07 — Roadmap authored. Grounded in: a six-agent architectural map (regions/state/deps/
  fragility/scaling/testability), two perspective re-maps (skeptical developer §3.1; big-data/
  analysis-systems §3.2), a five-claim correctness verification (§3.3 — 1 confirmed live bug
  [saved-result preprocessing provenance], 1 improvable [session-load visibility], 3 non-issues
  in the live path), and confirmed industry standards (§7). No milestones executed yet — this is
  the plan. First actionable items: Phase 0 (test tooling, logging, the two quick-win fixes,
  characterization goldens) + the coverage-first scientific-leaf tests.
