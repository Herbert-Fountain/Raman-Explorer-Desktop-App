# External code review — Raman Cell Explorer (2026-07-13)

**Reviewers:** two simulated external experts — a seasoned software architect and a
seasoned research data scientist — driven as a 36-agent fan-out review (11 subsystem
reviewers → adversarial verification of every high/critical finding → 3-lens forward
roadmap → synthesis). Every finding cites `file:line`; the high/critical set was
re-checked against current code (15 CONFIRMED, 5 narrowed, 0 refuted). Findings are
scored `Priority = (impact + risk) × (6 − fix_effort)`, 1–5 each.

> **Freshness note.** `docs/CODEBASE_HEALTH.md`'s at-a-glance table is dated 2026-07-09
> and is now ~4× stale (it predates the Phase-B decomposition). This review is graded on
> **current** ground truth (2026-07-13), verified independently:
>
> | Metric | Health-doc snapshot (07-09) | **Now (07-13)** |
> |---|---:|---:|
> | Largest module | `targeting_window` 7,329 L | **1,938 L** (`explore_window` 2,136 is now #1) |
> | Longest function | `open()` ~7,277 L | **`main()` 927 L** (CI-enforced ceiling) |
> | `except: pass` in src | ~95 | **0** |
> | Library `print()` | 182 | **94** |
> | `art[`/`_state[` subscripts | ~528 | **~373–428** |
> | Tests collected | 580 | **1,132** |
> | `validate()` enforced | 0 sites | **3 sites** (ingest + 2 explore) |

---

## Executive verdict

**This is unusually strong research code.** The scientific core (permutation statistics,
imaging geometry, the instrument driver, session persistence) is more rigorous and better
engineered than the large majority of published single-cell pipelines. The craftsmanship,
the honest docstrings, and the test/CI/notebook discipline are real assets.

**Does it need a refactor? No — the emergency refactor already happened.** The three
>1,000-line god-files the internal audit feared are gone; CI now enforces a 927-line
function ceiling and silent failures went from ~95 to 0. What remains is **not a rewrite**
but two finite jobs: (1) **finish** the decompositions that were mechanically *relocated*
but not *decoupled* (the god-methods became god-*objects* with implicit ~120-attribute
contracts), and (2) **build the data-model / integrity foundation** the paper and the
future ML depend on. The single biggest theme across both lenses: *the compute layer is
excellent and pure; the debt is that science-critical logic still lives in Qt closures and
the per-point provenance model is spec'd but production-dormant.*

The **highest-urgency items are scientific-integrity gaps, not code smells** — no spectral
QC gate, cosmic-ray despiking applied after averaging, nuclear/cytoplasm points
reconstructed (and silently mislabel-able) rather than stored, and single-batch inference
reported without a caveat. These are cheap to fix and are what a peer reviewer will probe
first.

---

# PART 1 — Developer / architect lens

## Overall architecture impressions

- **Layering is clean and acyclic.** `app → targeting/analysis → imaging → session → core`,
  derived from the real import graph. The `src/raman/` package migration is done well.
- **The pure/impure split is real where it counts.** `group_stats`, `correlation`,
  `cell_geometry`, `gating`, `preprocess`, `analysis_ingest` are Qt-free, numpy-only, and
  tested. This is the pattern to extend, not fix.
- **The "many small `cell_*`/`nucleus_*` modules" are a strength, not fragmentation** — a
  clean, cohesive, well-documented decomposition with co-located tests. Do **not**
  "consolidate" them.
- **The refactor is 80% done, and the last 20% is the decoupling.** `targeting_window` and
  `explore_window` shrank dramatically in *size* but the coupling did not fall: they are now
  **god-objects** — six bare mixins / ~70 methods sharing one mutable `self` blob whose
  ~120 attributes are all assigned mid-`open()`, with the "contract" carried in ~105 inline
  `# Phase-B: read by …` comments instead of a declared interface. The instrument driver and
  the `central_swapper`/`bridges` layer prove the team *can* decompose cleanly — that bar
  just wasn't applied once Qt widgets were involved.
- **Multiple half-finished migrations coexist.** There are ~4 parallel representations of
  "the session payload" (hand-rolled manifest, typed `AppState.to_dict`, `RamanDataset`
  seam, unwired `zarr` store). Several unused halves carry *green* round-trip tests →
  **false confidence**: a change to the live path leaves the dead path (and its passing
  tests) silently drifted.

## Actionable list — developer lens

### Tier A — correctness / safety (do soon)
| # | Finding | Location | Eff | Verified |
|---|---|---|---|---|
| D1 | **Divergent WITec export paths.** "Run pipeline" export skips the landmark-hull trust-region clip that the gate-panel export enforces → the *same* dataset exported via a different button can send the laser to extrapolated stage coordinates outside the fiducials. Extract one pure `plan_gated_targets(...)` all three export entry points call. | `targeting_acquisition.py:820-891` vs `:553-561` | L | reviewer conf 0.83 |
| D2 | **Co-primary raw-crop join is copy-pasted across 3 panel closures and has already drifted** (differing guards/try-except) — this is the code that decides which raw spectra feed the headline statistic, and it's the one science path left untestable. Extract `raw_coprimary_matrix(...)` (pure) + unit-test. | `group_stats_panel.py:216-242`; `ask_panel.py:180-198,361-381` | M | ✔ high |
| D3 | **`registration.py` interprets `source_size` with two contradictory axis orders** (`_apply_flip` uses `H,W`; `warp_image_into_target_frame` uses `W,H`). Dormant only because the Raman scan is square; a non-square scan mis-registers silently. Unify on one order, route both through `_apply_flip`. | `registration.py:48,84,169` | M | reviewer conf 0.70 |
| D4 | **The "stay LOUD" guard raises `NameError` in its own failure message** (`{module}` undefined) — it errors instead of reporting exactly when a data-losing diagnostic was downgraded. And the dangling-globals guard excludes `test_*`, so the guards don't guard the guards. | `test_no_bare_prints.py:204` | S | ✔ |

### Tier B — decoupling / testability (finish the refactor)
| # | Finding | Location | Eff |
|---|---|---|---|
| D5 | **`main()` is 927 L pinned *exactly* at the CI ceiling** — a comment edit trips the ratchet (literally commit `edd206e`). Lift the embedding-precompute closures (~100 L) into a small class; give the ratchet slack or exempt the named worst until decomposed. | `napari_explorer.py:392,597-703`; `test_codebase_metrics.py:17` | L/S |
| D6 | **`TargetingWindow` god-object: 6 bare mixins, ~121 `self._X` assigned in `open()`, ~247 read, no `__init__`/Protocol.** Give each subsystem a constructed object with a declared dependency list (or a `@dataclass TargetingWidgets` + `typing.Protocol` so it's mypy-checkable). One mixin at a time. | `targeting_window.py:37,161-860` | XL |
| D7 | **`ExploreWindow` god-object: 71 attrs materialized in `open()`, none in `__init__`** → the gating logic that decides which cells enter analysis is un-unit-testable. Declare the attribute surface in `__init__`; split `open()` into `_build_left/_build_right/_wire`. | `explore_window.py:35-45,1586-2136` | XL |
| D8 | **~150 L of provenance-record serialization live inside Save closures, duplicated ~4×** and unreachable by tests — these records *are* the paper's methods provenance. Extract `analysis/result_record.py` (pure, tested). | `ask_panel.py:589-734`; `group_stats_panel.py:363-429` | M |
| D9 | **`AcquisitionMixin` is a 1,868-L low-cohesion junk drawer** (banding + 3 export variants + blanks + coverage-scan load + acq-time UI). Split along the seams; a symptom of D1's duplication. | `targeting_acquisition.py:17` | L |
| D10 | **Class-wrap left every panel method fronted by a hand-maintained "capture-binding preamble"** (`_last = self._last; …`) — brittle boilerplate that hides real dependencies. Finish it: reference `self.X` directly, method by method. | `ask_panel.py`, `clustering_panel.py` | M |
| D11 | **Test holes in the mixin architecture:** the only full-build test `pytest.skip()`s on any exception, and per-method tests use `MagicMock()` self that fabricates *any* missing attribute → a routine refactor can green the fast suite and still ship a handler crash. Add a symtable/AST guard that every `self._X` read has a matching assignment. | `test_targeting_window.py:79-90,102-178` | M |

### Tier C — cleanup / hygiene
| # | Finding | Location | Eff |
|---|---|---|---|
| D12 | **~390 L of dead code**: three unused stitch seam-refinement algorithms (`refine_positions`/`_lsq`/`_constitch`) — 40% of the largest imaging module — plus a git-pinned `constitch` dep tied to them. Delete or move to `docs/`. | `stitch_montage.py:386-777` | M |
| D13 | **`zarr` session store is fully built + a hard core dependency but has zero production callers.** Either move `zarr`/`numcodecs` to an optional extra, or add one parity test so it can't rot. | `session_zarr.py`; `requirements.txt:36-37` | S |
| D14 | **Two parallel serialization impls** — typed `AppState.to_dict/from_dict` (tested) vs the hand-rolled live save (runs). The *tested* one is the one that does **not** run → schema drift risk for paper-relevant band bookkeeping. Pick one owner. | `app_state.py:360…` vs `targeting_session.py:146-162` | M |
| D15 | **Stale-but-authoritative docs.** `CODEBASE_HEALTH.md` headline ~4× stale (README calls it "the honest roadmap"); README says "~640 tests" (now 1,132); `explore_window.py` module docstring describes "86 nested closures" that no longer exist; `raman_dataset.py` header says `validate` is "not enforced" (it is, at 3 sites). Refresh; generate the size table from `test_codebase_metrics`. | `CODEBASE_HEALTH.md:89-92`; `README.md:94,104`; `explore_window.py:1-22` | S |
| D16 | **Unconditional `sys.path.insert` at import in two library modules** (dead shim; risks a duplicate `TargetPoint` class + broken `isinstance`). Delete. | `targeting.py:29`; `pointlist_export.py:23` | S |
| D17 | **`AppState`'s `MutableMapping` surface silently materializes ~75 phantom keys on iteration** (incl. live Qt handles) — the design spec says iteration should fail loud; it does the opposite. Make `__iter__`/`__len__` raise, or track assigned keys. | `app_state.py:540-549` | S |
| D18 | **CI holes:** the declared 3.12 floor is never tested (matrix is 3.14 only); `ruff` is `continue-on-error` + selects almost nothing; **no type-checker** despite an in-flight typed-state migration. Add a 3.12 job, an advisory→blocking `mypy`/`pyright` scoped to the pure modules. | `ci.yml:46-67`; `pyproject.toml:26,117` | M |
| D19 | **Scan rectangle hard-coded 82×82** in coverage math (drives which cells count as "validly measured"); **hard-coded constants + raw prints** in legacy CLI modules; **duplicated app-icon/AppUserModelID** padding the length-capped `main()`; **165-line changelog inside a test constant**; **`--backend ui`** advertised as a peer but crashes at the first grid move; **dep pins hand-maintained in two files**. | various | S each |

**Strengths to protect (do not "clean up"):** the pure stats core; the `cell_*`/`nucleus_*`
decomposition + methodology docstrings; the instrument driver + `DriverProtocol`
(lock-release-on-error, set-and-verify labels, decimal-comma parsing); `session_incremental`'s
verify-before-atomic-replace; the `central_swapper`/`bridges`/`gui_probe` layer; the bespoke
AST/symtable/print CI guards; and the `RESEARCH_NOTEBOOK.md` discipline.

---

# PART 2 — Data-scientist lens

## Overall impressions

The statistical core is a genuine **crown jewel** — exact `(count+1)/(N+1)` permutation
p-values, max-statistic FWER + permutation-FDR built from the *same* null (correctly chosen
because L2 normalization breaks BH's PRDS assumption), whole-cell permutation (so within-cell
points aren't pseudoreplicated), honest `NaN` effect sizes, and an independent-RNG bootstrap.
The ML experiment is equally mature: cell as the prediction unit, cross-cell steps fit *inside*
folds, OOF pooling, a permutation control, continuous target primary (7% positives), PR-AUC
for imbalance, and a morphology-only "is Raman even needed?" control. **This is above the bar
for most academic imaging pipelines.**

The gaps are **not in the estimators** — they're at the science/design boundary and in the
layer *below* alignment (spectral QC), which is where a single-batch viability paper is either
defensible or fragile.

## Actionable list — data-scientist lens

### Tier A — scientific integrity (do before the paper)
| # | Finding | Location | Eff | Verified |
|---|---|---|---|---|
| S1 | **No spectral QC gate.** The only per-spectrum handling is despiking — no detector-saturation, SNR, or off-cell/blank rejection anywhere. Saturated/dead/off-cell spectra average into per-cell means and enter the significant-wavenumber tests indistinguishably from signal. A reviewer's first question ("how did you QC?") has no answer today. Add a pure `spectral_qc.py` at the ingest choke-point; report an n-passed/failed-by-reason table. | `analysis_ingest.py:86-141`; `preprocess.py` | L | ✔ high |
| S2 | **Nuclear/cytoplasm points are reconstructed, not stored — and can silently mislabel.** `reconstruct_point_positions` infers `N=max(sub_idx)+1` and re-runs the n-dependent sampler; when acquisition dropped a point (routine for small/thin cells), the reconstructed pattern differs and points get assigned to the wrong region → confidently-wrong significant wavenumbers in the paired test. Persist the actual acquired positions (already in the exported WITec point list) and join by point name. | `nucleus_points.py:14-49` | L | ✔ CONFIRMED, reproduced |
| S3 | **Cosmic-ray despiking runs *after* sub-point averaging, and the co-primary RAW arm is never despiked at all.** A spike diluted to ~1/N survives the modified-z threshold but still biases the mean; the RAW arm carries un-removed spikes into the permutation test → narrow detector-artifact "significant" bands. Despike each sub-point (or median-combine) *before* averaging. | `pointlist_results.py:122-124`; `analysis_ingest.py:105` | M | ✔ CONFIRMED |
| S4 | **Random k-fold ignores spatial autocorrelation on the single slide → optimistic effect sizes.** All ~2045 cells are one slide; adjacent cells share focus/illumination/drift nuisance that random folds scatter across train/test. Add a spatial-block `GroupKFold` variant and report it as the honest number until a 2nd batch enables leave-one-batch-out. | `livedead_ml_experiment.py:128-137` | M | ✔ CONFIRMED |
| S5 | **Single-batch inference is never surfaced.** The permutation p-values are exact but conditional on one dish — batch/day/drift are perfectly confounded with the biological contrast, and nothing tells the reader. Add a "within-batch inference; population claims need ≥2 biological replicates" banner to output + saved provenance; plan batch as a blocking factor. | `group_stats.py:127-162`; panels | M | reviewer conf 0.82 |
| S6 | **No minimum-sample / permutation-resolution guard.** A 3-vs-3 comparison (`C(6,3)=20` relabelings, min two-tailed p ≈ 0.10) or a paired `n=5` (min p = 2/32 = 0.0625) can *never* reach α, yet the panels run and report "N significant." Warn/block when the achievable p exceeds α; show the achievable-p bound; enumerate exactly when the permutation set is small. | `group_stats.py:158,316` | S | ✔ CONFIRMED |
| S7 | **FL gate readout is uncorrected** — the intensity that *defines* the A/B split is a bare polygon mean, no local-background subtraction, flat-field opt-in. Live-vs-dead populations partly reflect *where in the field* a cell sat. Add per-cell annulus background (exclude other-cell pixels via the label mask) + flat-field on-by-default for the gating readout; record method + params. | `fl_channels.py:66-93,357,453` | M | reviewer |
| S8 | **Planned ML design has a latent label-leak.** The spec stores `fl_at_point` (per-point FL) as a feature *and* whole-cell FL as the target → an "FL token" would predict the FL label from FL. Add a hard rule + a feature-provenance tag: FL-derived fields may be targets/provenance, never inputs when the target is FL/viability. (Current experiments are clean — this is a *design* guardrail.) | `docs/…/per-cell-data-model-design.md:34,45` | S | reviewer |

### Tier B — reproducibility & data integrity
| # | Finding | Location | Eff | Verified |
|---|---|---|---|---|
| S9 | **The headline ML scripts don't run** — `import preprocess` (flat) broke at the package migration; "reproducible" is asserted in the README but false. Fix to `from raman.imaging import preprocess` + a smoke test so they can't rot again. | `livedead_ml_experiment.py:45-46` | S | ✔ CONFIRMED (reproduced) |
| S10 | **`git_commit` provenance ignores a dirty tree** — you run from source, so saved results often stamp a commit the code didn't match. Use `git describe --always --dirty`; factor into `provenance.git_stamp()`. | `group_stats_panel.py:373-377`; `ask_panel.py:609-613` | S | ✔ CONFIRMED |
| S11 | **No runtime environment captured in results** — a permutation p / Cohen's d is a function of numpy/scipy/sklearn; the stamp pins app code but not the libraries. Add `provenance.environment_stamp()` (~15 L). (The legacy CLI already does this — the interactive path regressed.) | panels | S | reviewer |
| S12 | **No dependency lock file** — pinned direct deps float the whole transitive closure (numba/llvmlite under UMAP; BLAS reduction order) — the exact layers the code already blames for its ~1e-15 nondeterminism. Commit `uv.lock` / a hashed compile; keep `requirements.txt` as the human-readable direct list. | repo root | M | ✔ CONFIRMED |
| S13 | **Non-finite cells are dropped from tests silently** — `n_a/n_b` shrink with no count, no ids, no audit entry (while user/region drops are logged meticulously). Return + surface + log the drop count; ideally route through the exclusion audit trail. | `group_stats.py:152-155`; `correlation.py:71-72` | S | reviewer |

### Tier C — scaling foundation
| # | Finding | Location | Eff |
|---|---|---|---|
| S14 | **Per-point spectra held twice in RAM** (float64 `MergedResult` + float32 `art`), both resident for the session → the proven float32 win saves nothing at the memory peak; this OOMs first at 100×. Keep only what later paths need (per-cell raw means + a single float32 CSR). | `explore_window.py:1458-1468`; `pointlist_results.py:113,120` | M |
| S15 | **The rich per-point provenance model is spec'd + unit-tested but production-dormant** (`build_point_provenance` self-referenced only); the one thing used — point positions — is recomputed from the outline, not captured. The scaling/ML foundation is half-built exactly at the point level where the novelty lives. (→ see roadmap Phase 1.) | `point_provenance.py`; `raman_dataset.py:42` | L |

**Strengths to protect:** the permutation/correlation engine (keep *exactly*); the
leakage-safe ML evaluation harness; the enforced `validate_or_raise` alignment net; the
`analysis_seed.py` single-source seeds; the fingerprinted embedding cache; `RESEARCH_NOTEBOOK.md`.

---

# PART 3 — Next major developments & implementation plan

All three architect lenses (science-first, data-platform, risk/adaptability) converged on the
same **phased** plan. The organizing principle: **the per-point provenance data model is the
keystone** — the paper's sub-cellular analyses, the scaling migration, and the future ML all
sit on it, so build it once, correctly, before the second batch of data lands. **Keep the XL
zarr migration off the paper's critical path.**

### Phase 0 — Integrity & reproducibility net *(do before any feature touching spectra/gating/ingest)*
0.1 **Spectral QC gate** at the ingest choke-point (saturation / SNR / off-cell), counted +
provenanced; fold in the silent non-finite drop so all dropped-cell counts report in one place.
*(S1, S3, S13 — M)*
0.2 **Honest inference reporting** — within-batch banner + minimum-sample/permutation-resolution
guard + study-level multiplicity note. Purely additive; makes single-dataset results
publishable. *(S5, S6 — S)*
0.3 **Reproducibility hardening** — repair the experiment scripts + smoke test; capture runtime
environment + a lock file + dirty-tree-aware commit in every saved result. *(S9–S12 — M)*

### Phase 1 — The per-cell/per-point data model *(the keystone — before ML, without zarr)*
1.1 **Persist per-point positions** through `MergedResult` + the merged npz + session (schema
bump + legacy fallback); label nuclear/cytoplasm from *stored* positions, not a re-inferred N.
This fixes the single most fragile science-carrying line. *(S2 — M)*
1.2 **FL gate readout correction** — local-background subtraction + flat-field on-by-default for
the gating readout (re-gate affected sessions; notebook entry). *(S7 — M)*
1.3 **Adopt the point-level obs table in `RamanDataset`** + compute/persist provenance once at
ingest (off-thread via `qt_worker`); **re-key `fl` by cell id**; enforce the cross-level
invariant (cell X == mean of its point spectra) in `validate_or_raise`. Behind the existing
`from_art`/`as_art` seam. **No zarr yet.** *(S15 — L)*

### Phase 2 — Scale & ML *(after the first dataset is frozen and the obs schema is stable)*
2.1 **Complete the zarr/AnnData migration** — out-of-core lazy reads, mmap BF/FL, chunk-level
incremental writes, a one-way legacy migrator behind a golden round-trip. *(XL — deferred)*
2.2 **Cross-batch identity + leave-one-batch-out ML** — stable id keyed on the Phase-1
provenance; RF spectrum-first baseline → token-fusion; report per-batch generalization, with
the FL-leak guardrail (S8). *(L)*
2.3 **Eliminate the double-resident per-point spectra** once the CSR layer is canonical. *(S14 — M)*

### Phase 3 — Adaptability paydown *(opportunistic, scoped to the science seam)*
3.1 **Collapse duplicated science into single pure seams** — one `plan_gated_targets` (D1), one
`raw_coprimary_matrix` (D2), one `result_record` (D8), one `git_stamp` (S10). *(M)*
3.2 **Typed accessors over string-key `art[]`/`_state[]` on the ingest path only** + decompose
*only* the ingest-threading slice of the god-objects. Add `MAX_FILE_LINES` as a third CI
ratchet. *(L)*
3.3 **Measured-position readback from the WITec driver** (supersede planned positions) — gated on
instrument access; not on the paper's critical path. *(M)*

## Is the structure adaptable?

**Mostly yes — it bends at the seams that matter and breaks in three identifiable places.**

- **Bends cleanly:** the `analysis_ingest` choke-point (QC + provenance + re-keying land in one
  verified place); the `RamanDataset.from_art/as_art` lossless strangler seam (add obs columns /
  swap backing store without touching ~15 consumers at once); `qt_worker.run_task` (heavy
  provenance won't refreeze the UI); the merged-npz parallel-array raise-on-mismatch guard
  (extends naturally to positions).
- **Breaks / friction:** (a) `MergedResult`/merged-npz have **no position field** — a
  schema-versioned format change; (b) the **`N=max(sub_idx)+1` reconstruction** is the single
  most fragile line, a hard prerequisite for any sub-cellular figure; (c) **`fl` is name-keyed,
  not cid-keyed** — fix while the model is open; (d) the ingest call threads through the
  `explore_window`/`targeting_window` **god-objects**, so every new provenance field plumbed
  through them adds friction (Phase 3.2's scope); (e) the full **zarr migration is XL** and
  rewrites session I/O — keep it off the critical path.

## Process recommendations (how to keep planning + implementation honest)

- **Data model as single source of truth.** Enforce the cross-level invariant + position-array
  parallelism in `validate_or_raise` so corruption *refuses to build* rather than silently
  mislabeling — the same discipline the choke-point already applies to row/wn alignment.
- **Mutation-test every science-behavior guard** (prove it goes RED on the bug it guards) and
  **probe bindings with distinct values** (equal values hide wrong bindings). Calibrate any QC/FL
  threshold on the real Huh7 data; never fabricate a domain value.
- **CI metric gates:** track `n_unmatched / n_excluded / n_qc_dropped / n_nonfinite_dropped` as
  first-class reported outputs, not silent side effects; add `MAX_FILE_LINES` and a
  string-subscript ceiling that can only trend down.
- **Keep the dual-lens adversarial review** for every quantitative/cross-module change (the dev
  lens checks the diff; the DS lens checks the domain inputs the tests never supply), and re-run
  after fixes. Keep goldens **few**; prefer static proofs + fast suite + adversarial review.
- **Notebook + provenance:** every change to *which spectra enter a statistic* (QC, FL
  background, position labeling, provenance, re-keying) gets a dated prose `RESEARCH_NOTEBOOK.md`
  entry committed *with* the code, and captures git-commit(+dirty) + environment + lock +
  calibrated thresholds so the methods section is regenerable.
- **Sequencing guardrail:** do Phase 0 first; do not let the XL zarr migration block the paper —
  planned positions (honestly labeled) + a QC-gated permutation test with an inference banner +
  corrected FL gates are publishable from a single dataset while batch 2 is acquired.

---

*Method transparency: findings marked ✔ were re-verified against current code by an independent
adversarial pass (0 refuted). Items marked "reviewer conf X" are the reviewer's stated
confidence and should be spot-checked at the cited `file:line` before acting. The `Priority`
scores are a triage aid, not a mandate.*
