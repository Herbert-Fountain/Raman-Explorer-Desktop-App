# Statistics-engine plan — two independent expert reviews (2026-07-21)

Both reviewers read the plan (`2026-07-21-statistics-engine.md`) **and re-verified its claims against the
code**, rather than reviewing the author's summary. Both returned **"Sound-with-changes"**: the diagnosis
holds and the design follows this repo's proven idioms, but each found blocker-grade gaps the plan does
not see. Fix these before Phase 1 is implemented.

---

## Reviewer A — senior developer (knows this codebase and its refactor history)
## 1. Verdict

**Sound-with-changes.** The diagnosis is accurate — I re-verified essentially every claim against the code and it holds — and the design genuinely copies this repo's proven idioms rather than inventing parallel ones. But one design gap is blocker-grade, one new refusal rule is built on a wrong reading of `_finalize`, and the plan is unaware of in-flight work in the two files it rewires.

---

## 2. Blockers

**B1 — `PreparedData` cannot represent the paired nuclear-vs-cytoplasm arm, which the plan calls its "first real deliverable."**

The nuc/cyt path (`src/raman/analysis/ask_panel.py:578-605`) is built from `art["point_spectra"]` (per-**point**, preprocessed) plus `mosaic_cells`, the nucleus mask, `reconstruct_point_positions`, `label_points`, and `paired_cell_deltas` (`src/raman/imaging/nucleus_points.py:52`, which means preprocessed points → `mean(nuc) - mean(cyt)`). `PreparedData` as specified is `X: (n_rows, n_wn)` with `ids` per **cell** and a `row_meta` that has no sub-point or region axis. So `question_map`'s `paired_region_difference` and the registry's `studentized_sign_flip` must either bypass `prepare()` — falsifying "ONE prepared-data contract" on day one — or require a point-level sibling that Phase 1 does not budget. Note also that this path has **no raw co-primary arm at all**, so the `default_arms=("preprocessed","raw")` rule in `QuestionType` does not apply to it.

Fix: either explicitly scope the paired test *out* of `prepare` in Phase 1 and say so in the plan, or add a `PreparedPoints` sibling (+~1 day) so Phase 3.3 has a home.

**B2 — Finding F1's "rejection is arithmetically impossible" is wrong for the shipped default correction, and Phase 5.2 builds a refusal on top of it.**

`_finalize` (`src/raman/analysis/group_stats.py:135-147`):
```python
p_raw = (count_ge + 1.0) / (n_perm + 1.0)
fwer_threshold = float(np.quantile(null_max, 1.0 - alpha))
fwer_sig = abs_obs > fwer_threshold
```
`fwer_sig` never touches `p_raw`; `fdr_sig` comes from `exp_v / r_obs`, also not `p_raw`. The `1/(n_perm+1)` floor binds only on `p_raw`, which is reachable only via the `corr == "raw"` branch of `_gs_sig_mask` (`src/raman/app/napari_explorer.py:311`). At `n_perm=200, α=0.001` the FWER threshold is ~the sample max of 200 draws — wildly unstable, but rejection is *possible*. A `min_attainable_p` refusal implemented as written would block legitimate FWER/FDR runs.

Two distinct phenomena are conflated:
- **Exhaustive-null granularity** (3v3 wells). The arithmetic is right *and does* bind the FWER path: a max-stat null with 10 distinct `|value|`s makes α < 0.10 unreachable. Keep this refusal, in Phase 5.
- **Monte-Carlo resolution** (`n_perm` vs α at the cell level). This is a *threshold-variance* warning (roughly `n_perm >= 10/alpha`) plus an honest p-floor note on the `raw` correction — not a refusal.

**B3 — Undeclared collision with in-flight `feat/stats-explainer` (37b537f).**

That branch adds `src/raman/analysis/stats_explainer.py` (332 lines) + `test_stats_explainer.py` (188), and modifies `src/raman/analysis/group_stats_panel.py` (+90) and `src/raman/analysis/ask_panel.py` (+35) — precisely the files rewired in Phases 1.4, 2.3 and 4.2. `build_group_stats_widget` is a 444-line closure-based builder; `_AskPanel` uses the capture-binding-preamble idiom documented at `ask_panel.py:1`. Land or abandon that branch before Phase 1 or Phase 4 inherits a three-way merge inside those two functions.

---

## 3. Corrections

**C1 — "three `st["background_spectrum"]` reads deleted … stops being read by any analysis panel" is false.** There are four readers: `group_stats_panel.py:256`, `ask_panel.py:245`, `ask_panel.py:425`, and `band_assignments_panel.py:304`. The fourth is in `raman/analysis/` and is not co-primary, so the runtime field survives Phase 1. State the residual dependency.

**C2 — Part 4D's `test_codebase_metrics` reasoning is backwards.** `MAX_FN_LINES = 796` (`src/test_codebase_metrics.py:17`) is a ceiling on the single longest function repo-wide. I measured it: `napari_explorer.py:main` is at **exactly 796**, `targeting_window.py:open` 747, `explore_window.py:open` 575, `build_group_stats_widget` 444, `_AskPanel._build` 265. Shrinking the panels puts no "downward pressure" on anything. The live risks are (a) `main` sits *at* the ceiling, so any incidental growth there fails CI, and (b) `MAX_SUBSCRIPTS = 427` (`:203`), which Phase 1 should *reduce* — worth claiming as a deliverable.

**C3 — The pooled-memory number contradicts the plan's own dataclass.** `PreparedData.X` is declared `float64` (plan line 224). 24 × 2000 × 668 × 8 = 256 MB preprocessed, 24 × 2000 × 1024 × 8 = 393 MB raw ≈ **650 MB**, not 330 MB — and `prepare_arms` holds both simultaneously by construction. Either declare `X` float32-preserving or fix the figure; the "no lazy loading needed" conclusion needs re-checking at 650 MB plus the resident source art.

**C4 — Adding `markers = [...]` does not exclude calibration tests from the default suite.** `pyproject.toml:105-109` has only `testpaths = ["src"]` — no `addopts`. Adding `addopts = -m "not calibration"` globally silently changes what every `pytest <path> -q` invocation runs, including the fast suite the discipline depends on. Use an explicit CI job / target instead.

**C5 — Line-reference drift throughout** (all material claims verified correct, but re-anchor before implementing): `group_stats_panel.py:208`→**256**; seeds `219,243,250`→**267,292,298**; every `ask_panel` seed cite is off by one (`248`→249, `262`→264, `428`→429, `443`→445, `604`→605, `707`→708, `819`→820); `alpha_spin` `:45`→**:95**; `_gs_sig_mask` `napari_explorer.py:310`→**:311**. Also `build_recipe.py` is at `src/raman/analysis/build_recipe.py`, not under `core/`.

Everything else I checked was right, including the harder claims: `spectra_raw` is background-subtracted pre-preprocess and uncropped (`analysis_ingest.py:282-284`), `round_filter` subsets it and passes `wn_raw` through (`round_filter.py:127`), `X_raw`/`wn_raw` are typed (`raman_dataset.py:57,59`), `_spike_crop_indices`/`spike_excluded_means` are as described, `paired_permutation_test` really does feed `deltas.mean(0)` to the same max-stat FWER (`group_stats.py:589,608,618`), `equivalence_test` really is a percentile bootstrap (`:351-354`), the nperm/alpha spin ranges are `(200, 500000)` and `(0.001, 0.5)` (`group_stats_panel.py:93,95`), `test_coprimary.py` has exactly 19 tests, `test_correlation.py` 8 with no calibration, and all of `0.1050 / 0.0575 / 0 of 668 / 599 of 668` match `RESEARCH_NOTEBOOK.md:362-363,509-510`. The `preprocess(mean)` vs `mean(preprocess)` inconsistency is real and is already logged as REG #1 in `docs/superpowers/planning-gaps-and-decisions.md:107`.

---

## 4. Improvements (ranked)

**I1 — The policy token will lie about spike exclusion on rehydrated sessions.** `spike_excluded_means` is a strict no-op when `point_spectra` is absent — the `coprimary.py` docstring names this case ("a legacy/rehydrated result") — yet `policy.spike_policy = SPIKE_POLICY_ID` would be stamped regardless. That is a token asserting a policy that could not be applied: exactly the class of defect this plan exists to kill. `spike_surviving` already distinguishes "no spikes found" from "no per-point data"; carry `n_points_available` into `PreparationPolicy`/`PreparedData` so the token is honest.

**I2 — The TOST calibration generator is under-specified because the margin is data-estimated.** `equivalence_test(margin_kind="cohens_d")` scales the margin by the pooled within-group SD estimated from the same data (`group_stats.py:356-363`). "A true difference exactly at the margin" is therefore a random target and a naive generator measures the wrong quantity. Specify: plant Δ = margin × *true* pooled SD, and report the margin-estimation contribution separately from the bootstrap coverage contribution.

**I3 — Move uncertainty #5 into Phase 0.** Measure, on the real well, how many rows `prepare_arms`' shared finite-row intersection actually removes, before Phase 1 lands. This is a change to a reported sample size on a shipped result; it belongs in the measurement-only phase, not as a Phase 1 side-effect discovered afterwards.

**I4 — Add a missing gate: the sensitivity arm's finite-row rule.** `prepare_arms` intersects on the cropped matrices; the sensitivity arm runs on the *uncropped* raw. A non-finite value outside the crop drops a row for the variants but not for either primary arm. Decide the rule and state it; today nothing does.

**I5 — Word the replication refusal against the existing primitive.** `batch_grouping.n_batches` (`batch_grouping.py:44`) excludes `LEGACY_BATCH`, so the operator's current legacy well reports **0**, not 1. The plan's warning text says "single batch"; make the condition `n_batches <= 1` and the text cover both.

**I6 — Drop the fabricated numbers from the mutation table.** M1's expected `2041 != 2044` reads as a measurement and is not one; per the project's no-fabricated-values rule, say "n differs" and fill it in from I3.

---

## 5. What to drop

**D1 — Phase 4.2 ("both panels render controls from the map").** F2 is real but it is a *presentation* divergence; the *computation* divergence closes the moment both panels go through `spec_for` + `engine.run`. Declarative control rendering is the expensive half and it is what will fight `_AskPanel`'s capture-binding preamble and the 444-line closure builder. Keep `spec_for`, the static "no direct `TestSpec(`" guard, and the cross-panel signature-equality test; drop the rendering.

**D2 — `grid` / `grid_max_residual_cm1` reserved in `PreparationPolicy` at Phase 1.** Uncertainty #4 admits the threshold isn't derivable yet. Reserving a field with exactly one legal value now means that when the canonical-grid design firms up you bump `PREPARE_CONTRACT_VERSION` and invalidate every token minted in between. Add them in Phase 5 with the version bump you'd need anyway.

**D3 — Registering `mean_diff` purely to refuse it (uncertainty #6).** The regression is already structurally impossible: `permutation_test` has no statistic parameter, and `test_studentized_fwer_is_near_nominal_where_the_mean_difference_is_liberal` (`test_group_stats.py:126`) asserts `fwer_mean > 2.0 * alpha` — it goes RED on any revert. The executable explanation belongs in the era table (§3B), which already carries it. Recommend **not** registering.

**D4 — Phase 2.4's `era_for_commit` + `legacy_spec_from_payload` + the provenance strip.** Two archived result shapes exist (`group_stats_result`, `ask_results`), on one machine, and the notebook already instructs regenerating everything from before 2026-07-21. This is a fully-specified migration for a population the operator has been told to discard. Keep the `stats_results` key and the read-only-legacy round-trip rule; defer the era machinery until there is an archived result worth preserving.

---

## 6. Sequencing

**0 → 1 → 2 → {3,4} → 5 is right**, and putting the measurement-only phase first is the strongest call in the plan. Four changes:

1. **Land or abandon `feat/stats-explainer` before Phase 0** (B3), not "sometime".
2. **Split Phase 5.2.** Its cell-level half — corrected per B2 into an `n_perm` vs α threshold-variance warning plus a p-floor note on the `raw` correction — is ~20 lines, needs none of the engine, and fixes a live UI foot-gun. Move it into Phase 0. The exhaustive-null refusal stays in Phase 5, where the well unit exists.
3. **Detach Phase 3.3's paired-test fix from Phases 1-2.** Its real dependency is B1, not the engine. Studentizing `paired_permutation_test` is a ~50-line change plus a calibration record, and it is the one shipped scientific path still running the pathology just fixed next door. Land it immediately after Phase 0 measures it.
4. **Reorder 4.2/4.3** so the cross-panel signature-equality guard lands *with* the first panel migration, not after both. A half-landed Phase 4 with one panel on `spec_for` is otherwise invisible.

**Blast radius if half-landed.** Phase 1 is the dangerous one: `prepare_arms` landing while the panels only partially migrate gives you two matrices again, now under a *claim* of unity. Make 1.3 and 1.4 one commit, with G-A and G-B as merge conditions, and keep the `DeprecationWarning` on the shim so a stray caller is loud. Phase 2 (warn-only `check_compatible`) is safe by design. Phase 3 half-landed is safe — records are additive.

**Effort.** ~9 days for Phases 0-4 is calibrated to human-days, not this repo's demonstrated pace. The closest analogue is Phase 2 itself: the `BuildRecipe` dataclass + canonical `signature()` + `from_parts` adapter + memoized tokens + the symtable AST drift-guard + adversarial-review fixes was four commits (`085219f`, `ed8c9de`, `cdf1b5b`, `810a5e5`) on **one day**, 2026-07-20. The studentization fix and the point-level despike fix both merged at 13:10 on 2026-07-21. Expect 3-4 days for 0-4 at this pace, with G-B (float32 raw arm) and Phase 3.3 the only genuine unknowns. That matters for the cuts above: at 9 days, D1 and D4 are essential; at 4 days they are merely worth doing.


---

## Reviewer B — data scientist (ML pipelines, analytical software, industry standards)
## 1. Verdict

**Sound-with-changes.** The diagnosis is accurate — I verified every defect claim and every quoted number against the code and `RESEARCH_NOTEBOOK.md`, and found no fabrication. Phase 1 is the right first move. But there are three integration blockers the plan does not see, one conceptual error at the heart of `check_compatible`, and a sequencing inversion that leaves a live miscalibrated scientific path shipping for another week.

---

## 2. Blockers

**B1 — `band_assignments_panel.py` is a fourth `raw_coprimary_matrix` caller the plan never mentions.**
`C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\src\raman\analysis\band_assignments_panel.py:309` calls `_cop.raw_coprimary_matrix(br, np.asarray(ids), wn, bg)`. The plan's Appendix "Modified" list omits the file; §3E Phase 4 says "module deleted". That deletes the Band Assignments tab's Raw arm. It also breaks §1A's claim that `st["background_spectrum"]` "stops being read by any analysis panel (three call sites)" — there are **four** readers (`group_stats_panel.py:208`, `ask_panel.py:245`, `ask_panel.py:425`, `band_assignments_panel.py:304`), and the fourth is not part of the co-primary permutation path.

**B2 — the panels cannot reach `X_raw`; `prepare(dataset, …)` has no dataset to take.**
`ResultsWindow` builds `ctx` as a `types.SimpleNamespace` projection of `art` (`src\raman\analysis\results_window.py:175-210`). It exposes `get_data` (spectra+ids), `wavenumbers`, `area`, `fl`, `fl_cid`, `ids`, `gate_group`, `app_state` — and **not** `spectra_raw` / `wn_raw` / the art itself. The raw keys do exist on the analysis-facing art (`src\raman\app\explore_window.py:1587-1589` copies `spectra_raw`/`point_spectra_raw`/`wn_raw` onto `self._art`, round-filter-aligned), so the data is there — but Phase 1.4 ("panels call `prepare_arms`") silently requires a ctx contract change plus updates to the three `_Ctx` test doubles (`test_analysis_panel.py:44`, `test_band_assignments_panel.py:28`, `test_shape_clusters_panel.py:326`). A stub that lacks the new attribute will make `prepare` degrade or raise inside a worker thread and blank the panel — the exact failure mode `feedback_boot_after_construction_changes` was written for. Not costed; belongs in 1.4 as an explicit sub-task with a ctx-contract test.

**B3 — `prepare_pooled(handles)` has no headless way to materialize a well.**
`WellHandle` (`src\raman\session\experiment.py:22`) is deliberately lightweight — "never bf_img/labels/FL arrays". The only path from a handle to an art is `swap_active` (`experiment.py:102`), which drives the *single* shared `AppState` through a Qt `driver` protocol (`load(path)` → `_load_session_path` → forced synchronous rebuild). There is no `art_for(handle)`. So `prepare_pooled` as specified needs a new headless per-well build path (session_io load + `build_art_from_merged` off the shared state), which is a substantial piece of work not in the 3–4 day Phase 5 estimate. This also resolves the plan's own uncertainty #7: M1+M2 *have* landed on `main`; what is missing is not the handle but the materialization.

**B4 — the staleness pin plus full-size records makes any edit to `group_stats.py` a multi-hour gate.**
§1D says `records.json` holds n_rep ≥ 2000, G-C says "for every registered combination" on the real dataset shape. Using the notebook's own measured cost (2044×668, 0.44 s per 50 permutations ⇒ ~8.8 ms/perm), one replicate at n_perm=500 is ~4.4 s; n_rep=2000 is ~2.4 h **per combination**. Ten combinations ⇒ ~24 h. `test_records.py` then makes that re-run mandatory whenever the module's AST hash moves. Compounding it: the plan pins **module-level** hashes (`stat_registry.py` / `group_stats.py` / `correlation.py`), and `ast` retains docstrings as `Constant` nodes — in a repo where every function carries a 20-line docstring that gets edited constantly, this pin will fire on prose edits. The cited precedent does not support module-level: `docs\superpowers\specs\2026-07-20-m4-swap-cost-measurement-and-rescope.md` G1 pins *named functions* (`build_art_from_merged` + `RamanPreprocessor.transform/fit_transform`). Phase 3's "~2 days" contains none of this compute.

**B5 — `check_compatible` conflates validity with power, and cannot see the data it needs.**
Two separate errors:

- *Max-stat FWER on a native-scale statistic is not invalid.* Single-step max-T controls FWER under subset pivotality regardless of scale; heterogeneity across the family costs **power**, not error control. The notebook says this itself: the sign-flip null "is exact under sign-symmetry, so this is not the Janssen anti-conservatism". So the proposed hard `StatSpecError` for `sign_flip_mean` + `maxstat_fwer` refuses a **valid** test. That is a regression in capability dressed as a correctness guard.
- *The Janssen condition is a property of the data, not the spec.* `mean_diff` + `label_permutation` is exact under strict exchangeability; it only fails under the equal-means null with unequal n **and** unequal variance (`n_A/N = 1/2` **or** equal variances suffices — see `group_stats.py:207` docstring). A registry lookup keyed on `(statistic, correction, null)` cannot evaluate that. As specified, `check_compatible` will be simultaneously over-strict (refusing valid paired tests) and under-strict (it would pass `mean_diff` on a balanced design and fail it on an unbalanced one identically).

---

## 3. Corrections

| # | Plan claim | Correct answer |
|---|---|---|
| C1 | "`to_persisted`/`from_persisted` round-trip (`app_state.py:196-210`)" | No such API. It is `AnalysisState.to_dict` / `from_dict` (`src\raman\core\app_state.py:191-212`). `SAVABLE_KEYS` at `:27` is correct. |
| C2 | Persisted results are `group_stats_result` + `ask_results` | There is a **third**: `field_reconstruction_result`, also in `SAVABLE_KEYS` (`app_state.py:33`) and in `AnalysisState`. The era table / `stats_results_view` must either cover it or explicitly exclude it. |
| C3 | "three `st['background_spectrum']` reads deleted" | Four readers exist (see B1); one is not a co-primary path and cannot be deleted by this work. |
| C4 | "`seed=0` is hardcoded at every one of the five call sites" then lists ten line numbers | There are **ten** statistical call sites (`group_stats_panel.py:219,244,250`; `ask_panel.py:249,264,429,445,605,708,820`). "Five" is the count of distinct test *functions*. Fix the wording — the migration surface is ten. |
| C5 | F1: "the UI lets the operator select a combination in which rejection is arithmetically impossible" | True only under the **Raw p** correction (`_gs_sig_mask`, `napari_explorer.py:311`, uses `p_raw < alpha`, floored at `1/(n_perm+1)`). Under max-stat FWER the threshold is `np.quantile(null_max, 1-alpha)` (`group_stats.py:137`), an interpolated order statistic — rejection stays *possible*, just estimated from ~1 draw. Under perm-FDR, `exp_v` can be exactly 0 ⇒ FDR 0 ⇒ rejection possible. The honest warning is "at N=200, α=0.001 the FWER threshold is an unusable order statistic and the raw-p path cannot reject at all", not "impossible". |
| C6 | The AST-hash precedent is M4 guard G1 | G1 is a **per-function** hash of named functions; the plan generalizes it to whole modules, which is materially noisier (see B4). |
| C7 | `PreparationPolicy` fields `crop / despike / despike_threshold / baseline / baseline_params / denoise / normalize` | These duplicate `RamanPreprocessor.params` (`src\raman\imaging\preprocess.py:178-194`), already captured verbatim as `BuildRecipe.preprocess_config` (`build_recipe.py:108`). The plan creates a **second source of truth for preprocessing config** — the exact defect class it exists to eliminate. The `assert policy == policy_from_preprocessor(pre, …)` in the `source="X"` branch is the tell that the author knew they could diverge. Embed `preprocess_config` verbatim instead. |
| C8 | `measure_error_rate(spec, generator, n_rep, *, planted=None)`; `CalibrationMeasurement` fields | Neither carries a **seed**. A "durable scientific evidence" record you cannot re-run bit-for-bit is not evidence. Add `seed` to both. |
| C9 | Uncertainty #7 (plate Phase 1 state unverified) | Resolvable: `Experiment` / `WellHandle` / `swap_active` are on `main` (`src\raman\session\experiment.py`). The gap is headless materialization (B3), not the handle. |
| C10 | Defect 1: "the raw arm went from 0 of 668 to 599 of 668" | Correct as quoted (`RESEARCH_NOTEBOOK.md:193-194`), but that measurement was made under the **old mean-difference** statistic. The current count is 617 (`RESEARCH_NOTEBOOK.md:114`). Don't let 599 read as today's number in the era table (§3B `pre-1.a` row is fine; the Part 0 prose is ambiguous). |

Everything else I checked held: `coprimary.py:80` re-joins `br.spectra`; `spike_threshold` has no caller passing it and is guarded only by the tripwire at `test_coprimary.py:254`; the 19 tests and the real-`band_09` fixture proofs at `:107,:213,:288` exist; `paired_permutation_test` really does feed a native-scale `deltas.mean(0)` to max-stat FWER (`group_stats.py:588,606,616`); `equivalence_test` really is a percentile bootstrap at `(1-2α)` (`group_stats.py:344`); `n_perm` min 200 / `alpha` min 0.001 (`group_stats_panel.py:43-46`); no `markers` in `[tool.pytest.ini_options]`; `spectra_raw`/`wn_raw` are float64-axis, round-filter-aware (`round_filter.py:104-114`), and the `wn_raw[kept] == wn` assertion will hold exactly because both come from the same float64 array. The quoted notebook figures (92–100 of 668, 0.0000 vs 0.0467, 434 true nulls, 2936/1093 cm⁻¹) are all verbatim from `RESEARCH_NOTEBOOK.md:125-129`.

---

## 4. Improvements, ranked

**I1 — Replace the categorical scale gate with a measured max-attribution diagnostic.** The notebook already computed the right statistic: *what fraction of the family ever attains the per-permutation maximum* (92–100/668 for `|delta|`; all 40/40 for `|t|` in the synthetic control). The calibration harness runs the null anyway, so record `max_attainment_fraction` per (statistic, null, data-shape) and gate on the **measurement**, warning below a threshold. This (a) is honest that the issue is power not validity, (b) resolves plan uncertainty #3 (Spearman under ties) automatically instead of leaving it open, and (c) survives statistics nobody has thought of yet. This is the single highest-value change.

**I2 — `check_compatible` must take the prepared data.** Signature `check_compatible(stat, corr, null, prepared)`. Then the Janssen rule becomes what it actually is: refuse `mean_diff` under `label_permutation` **when** `|n_a/N − 0.5| > tol` and the variance ratio is away from 1 — computable from `PreparedData`, and reportable in the refusal message with the actual numbers (as `group_stats.py`'s docstring already does).

**I3 — Move the science fixes ahead of the plumbing.** See §6.

**I4 — `PreparationPolicy` embeds `preprocess_config` verbatim.** Fields become `{arm, source, preprocess_config, spike_policy, background, aggregation, contract_version}` — seven, no sync surface, `policy_from_preprocessor` becomes `_preprocess_config_of(pre)` (already exists in `build_recipe.py`). The `aggregation` field is the genuinely new one and the plan is right that it is the highest-value addition.

**I5 — `stats_engine.run` must verify its own provenance claim.** The purity guard proves `run(spec, arms)` reads no globals; nothing proves `spec.dataset_tokens` describes `arms`. Add `assert dict(spec.dataset_tokens) == {a: p.token() for a, p in arms.items()}` as the first statement, with its own mutation (M13). Without it, `dataset_tokens` is a claim, not a fact — and it is the field the whole ML-seam argument (§2A justification 1) rests on.

**I6 — Fix the TOST calibration target for an *estimated* margin.** With `margin_kind="cohens_d"` (the default), the equivalence band is `margin × pooled sample SD` — a **random** bound. A calibration that plants a difference at `margin × true SD` and tests against the estimated one is measuring a different procedure than the app runs. Specify the generator to plant at the true-SD margin and report both the achieved rate and the margin's sampling variability; otherwise this test will look fine while the shipped TOST is off. This is exactly the class of decorative calibration the review brief asks about.

**I7 — Report both per-arm n and the intersected n, and state the methods consequence.** §1A behaviour-change 2 calls shared row-dropping "a correctness improvement". It is, for comparability — but the NaN sources are in the *preprocessed* arm (arPLS non-convergence, L2 of a null spectrum); the raw arm has none. So intersecting makes the RAW arm's sample **preprocessing-dependent**, in the arm whose entire purpose is to be preprocessing-independent. Keep the intersection, but report `n_by_arm` *and* `n_intersect`, name `dropped_ids` in the caption, and put this in the notebook entry as a methodological decision, not a bug fix.

**I8 — Per-function, docstring-stripped AST pin; drop full-size to n_rep=500.** Hash only the registered `compute`/`permute` callables via `ast.dump` after stripping docstring `Expr` nodes. And n_rep=500 gives a Clopper–Pearson half-width of ~0.019 at α=0.05 — ample to separate 0.05 from 0.09, which is the decision being made. That takes the re-measurement gate from ~24 h to ~5 h and makes the pin livable.

**I9 — Decide the MLflow relationship explicitly.** `docs\superpowers\plans\2026-07-15-experiment-plate-ml-program-plan.md` Task 0.9 already mandates "MLflow local file-store logging of params/metrics/artifacts + a run-fingerprint = data hash + versions + git SHA + determinism flags". That fingerprint is `RunSpec` under another name. The stats plan discusses the ML seam at length and never mentions MLflow. Either log `TestResult` to the same local store (a stats run is a run: params = spec, metrics = achieved α / n significant, artifact = the masks) or say plainly why stats results stay in the session bundle. Two parallel provenance systems is how these things rot.

**On tooling, since you asked directly:** `TestSpec` is *not* meaningfully reinventing MLflow/Hydra/DVC, and I would not import any of them for this. MLflow tracks *runs*; `TestSpec` declares *what was computed*, which MLflow has no opinion about. Hydra solves config composition across many entry points — you have two panels. DVC versions data — the repo tracks code only and `BuildRecipe.band_content_hash` already content-addresses the data (`build_recipe.py:196`), which is genuinely better than most industrial setups that log parameters and hope. The one standard piece worth considering is **pydantic v2** for the spec dataclasses: free JSON schema, discriminated-union versioned migration for the era table, and real validation errors. But `BuildRecipe` is a frozen dataclass with a canonical-JSON `signature()` and a symtable purity guard that demonstrably works in this repo, and consistency with a proven local idiom beats a new dependency. Keep the dataclasses. Where the plan *is* right to be bespoke: sklearn `Pipeline` cannot express "the same rows, two preparations, compared" — that is a co-primary contract, not a transformer chain, and `prepare_arms` is the correct shape for it.

---

## 5. What to drop

- **`run_spec.py` / the `RunSpec` base (Phase 2.1).** Speculative generality: there is exactly one consumer, and the ML plan has already committed to MLflow for the other half. The load-bearing shared piece is `unit_for(scope)` — ship that as a standalone function in Phase 5.1 (or earlier) and extract a base class when `MLRunSpec` actually exists and you can see both shapes. Extracting a base from one instance is guessing.
- **`grid` / `grid_max_residual_cm1` in Phase 1.** Reserved-but-constant fields buy nothing: a pooled result is already distinguishable by `row_meta` and `scope`, and `contract_version` exists precisely so fields can be added later. Add them in Phase 5 with real semantics.
- **Phase 4.2 "both panels render controls from the map".** This is a small declarative-UI framework for two panels, and it puts widget construction behind a data table — the highest-risk edit category in this codebase per your own boot-after-construction rule. Keep 4.1 (`spec_for` as the single constructor) and 4.3 (cross-panel spec equality + the static "no direct `TestSpec(`" guard) — those give you the anti-drift property. What each panel *offers* can stay hand-written.
- **Three version stamps (`PREPARE_CONTRACT_VERSION`, `STATS_ENGINE_VERSION`, `engine_version` on `RunSpec`).** One stamp, folded into the signature. Three will drift and none of them will be the one you check.
- **`question_map.QuestionType.interpretation`.** `src\raman\analysis\ask_summary.py` already owns interpretation text. Don't create a second key space for it.

---

## 6. Sequencing — I disagree with one thing, strongly

The plan's order is `0 → 1 → 2 → {3,4} → 5`, with the paired-test studentization and the TOST bootstrap fix buried in **Phase 3.3, at day ~7–9**.

Change it to: **0 → 3.3 → 1 → 2 → 4 → (3.1/3.2) → 5.**

Reasoning:

1. `paired_permutation_test` is a **shipped scientific path** (nuclear-vs-cytoplasm, a result the operator has already produced) running the exact loud-band pathology that was diagnosed and fixed next door on 2026-07-21. Nothing about studentizing a sign-flip statistic requires `PreparationPolicy`, `TestSpec`, or a registry to exist — it is ~20 lines in `group_stats.py` plus a calibration measurement. Holding it behind two phases of plumbing means a week of continued exposure for zero engineering benefit.
2. The plan already half-argues this itself ("may deserve to jump the queue ahead of the plumbing"), then doesn't commit. Commit.
3. Phase 0 genuinely belongs first and the plan is right about why — it sizes 3.3 and it is pure measurement. Keep it, but scope it to `sign_flip_mean`, `spearman_rho`, and the two TOST arms; the two-group case is already measured (`test_group_stats.py:126` + the notebook's 2000×500 run).
4. Phase 1 before Phase 2 is correct, and Phase 1 is the right first plumbing step — it is the only piece that removes a *structural* second source of truth. Phase 3.1/3.2 (the standing test category) legitimately needs the registry, so it lands after Phase 2; only 3.3 moves.
5. Phase 5 should be re-estimated against B3, not against "gated on plate Phase 1". The handles exist; the headless materialization does not. Realistically 5–7 days, and the `min_attainable_p` refusal (5.2) should be pulled forward into Phase 2 — it needs nothing from the plate layer and it closes F1 at the cell level today.

**On gate G-B (float32 raw arm):** right to exist, wrong weight. "Phase 1 stops if the masks aren't bit-identical" over-dramatizes a fallback whose cost is known in advance and trivial at the current scale — widening `spectra_raw` to float64 for one well is ~8 MB (2044 × 1024 × 4 extra bytes), not the ~200 MB figure, which is the *24-well pooled* number. Decide now: if masks differ, widen and record the RSS delta; don't stop. Note also that whichever way it goes, switching the raw arm from `br.spectra` (float64) to `X_raw` (float32) changes published numbers and needs a methods note regardless of whether the masks happen to match.
