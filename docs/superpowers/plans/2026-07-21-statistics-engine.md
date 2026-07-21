# Statistics engine — implementation plan (v2)

**Date:** 2026-07-21 (v1), revised 2026-07-21 (v2) after two independent expert reviews.
**Status:** Plan. Direction approved by the operator. **No production code written for this document.**
**Anchor commit:** every file:line citation below was re-verified against `main` at **`9bd0747`**
("merge: brightfield RGB->gray 2.6x faster…"). v1 was written against `912183c`; the
`feat/stats-explainer` branch has since **landed** (`77d4ef0`), which moved most line numbers in
`group_stats.py`, `group_stats_panel.py`, `ask_panel.py` and `napari_explorer.py`. **All citations in
this document are v2 citations.** If you are reading this at a later commit, re-anchor before trusting
a line number; the *claims* are the durable part.

**Companion documents:**
- `docs/superpowers/plans/2026-07-21-statistics-engine-REVIEWS.md` — the two reviews this revision answers.
- `docs/methods/unequal-group-sizes-and-studentized-permutation.md` — landed on `main` 2026-07-21; it is
  the methods write-up for the two-group studentization and is the model for the notes this plan requires.
- **"Changes from v1"** is the last section of this file. Read it if you read v1.

**One-line thesis (unchanged, and both reviewers endorsed it).** The statistical *methods* in this
repository are strong. The *plumbing into them* — which matrix, prepared how, tested with which
statistic, at what actually-achieved error rate — is implicit, duplicated, and unverified. This plan
makes all four of those things **declared data** that travels with every result, and makes the fourth
(achieved α) a standing test category.

---

## How to read this plan

Every phase below states, in this order: **files touched → what "done" means → test strategy → how it is
verified → revert story**. Phases are independently landable. Where the reviewers left a question open,
this document **decides it** and gives the reasoning; §5 collects those decisions, §6 lists the reviewer
recommendations that were **rejected**, with evidence, and §7 lists what genuinely still needs the
operator. The implementer should not need to ask anyone anything.

---

## Part 0 — What is true in the code today (re-anchored at `9bd0747`)

### Defect 1 — the co-primary RAW arm was never despiked

**Real, and FIXED (2026-07-21).** `analysis_ingest.spike_excluded_means`
(`src/raman/analysis/analysis_ingest.py:47`) is the single point-level cosmic-ray exclusion, applied
before the per-cell mean is formed (`analysis_ingest.py:246-261`), and `coprimary.raw_coprimary_matrix`
re-sources the affected rows through it (`src/raman/analysis/coprimary.py:89-95`).

**Two numbers, and they are not the same number.** `RESEARCH_NOTEBOOK.md:1180-1181` records that the raw
arm went from **0 of 668** to **599 of 668** significant wavenumbers when the exclusion landed — but that
pair was measured under the *old, unstudentized mean-difference* statistic. Under today's shipped Welch
statistic the current raw count is **617** (`RESEARCH_NOTEBOOK.md:1101`: "the change takes the significant
counts from **599 → 617 (raw)** and **77 → 235**"). *Use 617 when describing today; use 599 only when
describing the `pre-1.a` era.* (Reviewer B, C10.)

**The structural cause is still present.** The fix works by *two code paths agreeing to call one helper*,
not by there being one path. Three separate things still independently reconstruct "the analysis matrix":

| Path | Where | What it produces |
|---|---|---|
| preprocessed arm | `analysis_ingest.build_art_from_merged` (`:169`) → `art["spectra"]` | cropped, despiked-by-repair, background-subtracted, baselined, L2, stored float32 (`:38`, `:317`) |
| raw arm | `coprimary.raw_coprimary_matrix(br, ids, wn, bg)` (`coprimary.py:46`) | re-joins `br.spectra` (`:80`), re-subtracts background (`:98`), re-derives the crop by `searchsorted` (`:85-86`), patches spike rows (`:89-95`) |
| sensitivity arm | `group_stats.sensitivity(raw_full, raw_wn_full, …)` (`group_stats.py:533`) | variant preprocessors applied to the raw arm's *uncropped* output (`group_stats_panel.py:425-427`) |

Three reconstructions of one quantity, kept consistent by comment and by test rather than by construction.

### Defect 2 — `coprimary.py` re-joins `br.spectra` directly

**Confirmed, still true.** `src/raman/analysis/coprimary.py:80`:

```python
full_X = np.asarray(br.spectra, dtype=float)[rows]   # fancy index: a copy, safe to rewrite
```

A second source of truth for a matrix the ingest choke-point already produces. Concretely:

- **The raw arm bypasses the choke-point.** `build_art_from_merged` is where exclusion, the frozen-labels
  refusal (`analysis_ingest.py:237-242`) and `RamanDataset.validate_or_raise` (`:406`) live. The raw arm
  re-derives from `br` and touches none of them. It is correct today only because callers happen to pass
  `ids` that already came through the choke-point.
- **The art already carries the right thing and it is being ignored.** `art["spectra_raw"]`
  (`analysis_ingest.py:283-284`, `:393`) *is* the background-subtracted, spike-excluded, pre-preprocessing
  per-cell means; `art["wn_raw"]` (`:394`) is its native axis; `round_filter` passes `wn`/`wn_raw` through
  untouched and filters the cid-keyed `point_spectra_raw` by cell (`round_filter.py:127`, `:133`).
  `RamanDataset.X_raw` / `.wn_raw` are typed fields (`session/raman_dataset.py:57,59`), mapped from the
  art at `:76` and populated by `from_art` (`:121`, `:134-136`).
- **Two live divergence risks no test would catch at runtime.**
  1. **Background.** The raw arm subtracts `st["background_spectrum"]` — read at
     `group_stats_panel.py:385`, `ask_panel.py:252`, `ask_panel.py:432`, `band_assignments_panel.py:304`
     (**four** readers, not three — Reviewer A C1 / Reviewer B B1). It is a runtime-only `AppState` field
     with exactly one writer (`app/explore_window.py:1597`) and a load-path reset at
     `targeting_session.py:1248-1255`. The preprocessed arm's background is
     `mean_blank_spectrum(point_spectra) if recipe.background_on` (`analysis_ingest.py:208`). Same vector
     **only if** the build that wrote the field is the build that produced the art on screen.
     `spectra_raw` needs no such coincidence — it is already subtracted.
  2. **Despike threshold.** `raw_coprimary_matrix`'s `spike_threshold` defaults to
     `DESPIKE_THRESHOLD_DEFAULT` (`coprimary.py:25,48`; `preprocess.py:42` = 7.0) and **no caller passes
     it**. If `configs/config.yaml:55` moves off 7.0 the preprocessed arm follows the config and the raw
     arm silently does not. The only guard is a unit test asserting the shipped config still equals the
     default (`test_coprimary.py:252`) — a tripwire, not a fix.
- **The arms can still land on different rows.** `permutation_test` drops non-finite rows *independently
  per arm* (`group_stats.py:320-323`); `spearman_perm` does the same but at least *reports* the count
  (`correlation.py:72-74`, `n_dropped`). The correlate path has a UI string for the divergence:
  `"⚠ raw/preprocessed used different cell counts"` (`ask_panel.py:492`). Same n is observed, not guaranteed.

### Defect 3 — the choice of statistic is hardcoded

**Confirmed.** `group_stats.permutation_test` (`group_stats.py:230`) computes the Welch statistic
unconditionally (`_welch_t` at `:216`); there is no parameter for it. `paired_permutation_test` (`:616`)
hardcodes the sign-flip mean (`obs = deltas.mean(0)`, `:649`). `correlation.spearman_perm`
(`correlation.py:66`) hardcodes Spearman ρ. `seed=0` is hardcoded at **ten** statistical call sites, not
five (Reviewer B, C4 — "five" was the count of distinct test *functions*):

| File | Lines |
|---|---|
| `group_stats_panel.py` | `396`, `421`, `427` |
| `ask_panel.py` | `256`, `271`, `436`, `452`, `612`, `715`, `827` |

The *correction* is user-selectable but only post hoc: the result carries all three masks and
`_gs_sig_mask` picks one afterwards (`napari_explorer.py:310-314`).

**The consequence that matters most.** Because the statistic is not declared, nothing checks whether it
is *appropriate* for the correction it is paired with. The notebook's measurement
(`RESEARCH_NOTEBOOK.md:1112-1116`): the max-statistic FWER null on an unnormalised, native-scale statistic
is dominated by the loudest bands — the per-permutation `max|delta|` landed on ~92–100 of 668 wavenumbers,
concentrated at 2936 and 1093 cm⁻¹, scoring **0.0000** power among 434 true nulls where `max|t|` scored
**0.0467**.

**Read that correctly — and v1 read it wrong.** This is a **power** failure, not an error-control failure.
Single-step max-T controls FWER under subset pivotality *regardless of the statistic's scale*;
heterogeneity across the family costs power. The notebook says so itself: the sign-flip null "is exact
under sign-symmetry, so this is not the Janssen anti-conservatism". §1C is redesigned accordingly.

**It is still shipping.** `paired_permutation_test` — the nuclear-vs-cytoplasm test — feeds the
native-scale `deltas.mean(0)` (`:649`) into an exact sign-flip null (`:659-670`, `null_max[i] = d.max()`
at `:668`) and thence to the *same* max-statistic FWER via `_finalize` (`:678`, whose
`fwer_sig = abs_obs > np.quantile(null_max, 1-alpha)` is at `:160-161`). Valid, but structurally unable to
see the quiet fingerprint region. Fixing it is **Phase S**, and it is decoupled from all the plumbing.

### Defect 4 — nothing checked that the stated α was the achieved α

**Confirmed as a category gap, with exactly one instance closed.**
`test_group_stats.py:126` (`test_studentized_fwer_is_near_nominal_where_the_mean_difference_is_liberal`)
is a genuine H0-true calibration test at the real group sizes (1908 vs 136, SD ratio 1.2278 —
`RESEARCH_NOTEBOOK.md:854`), asserting achieved FWER < 1.8α for the studentized statistic and > 2α for the
mean difference. Written by hand, for one statistic, as part of that fix.

**No other test in the repository measures an achieved error rate.** `test_group_stats.py` has 41 tests,
`test_correlation.py` 8 (none calibration), `test_coprimary.py` 19. The equivalence tests check behaviour
(`test_underpowered_study_cannot_declare_equivalence`, `:560`) but never the TOST error rate. The paired
test has `test_paired_permutation_null_is_quiet` (`:454`) — a single-draw sanity check, not a rate.

| Shipped test | Statistic | Scale | Correction | Calibration measured? |
|---|---|---|---|---|
| `permutation_test` (`:230`) | Welch t | unitless | max-stat FWER, perm-FDR | **FWER yes** (`test_group_stats.py:126`). **FDR: no.** |
| `paired_permutation_test` (`:616`) | mean of paired deltas | **native** | max-stat FWER, perm-FDR | **No** |
| `spearman_perm` (`correlation.py:66`) | Spearman ρ | unitless [-1,1] | max-stat FWER, perm-FDR | **No** |
| `equivalence_test` (`:404`) | percentile-bootstrap CI on delta at (1-2α) (`:411`, `:466`) | native | none (per-wn) | **No** |
| `paired_equivalence_test` (`:482`) | percentile-bootstrap CI on paired mean | native | none | **No** |

The TOST arms are the ones to bet on failing: a **percentile** bootstrap CI has only first-order coverage
accuracy, and TOST inverts the CI, so under-coverage translates directly into declaring equivalence too
often — the anti-conservative direction, on the test whose entire purpose is a positive claim of sameness.

### Findings, corrected

- **F1 — `n_perm` interacts with `alpha`, and v1 got the consequence wrong.** `_finalize`
  (`group_stats.py:140-181`) computes three things from different inputs:
  ```python
  p_raw          = (count_ge + 1.0) / (n_perm + 1.0)        # :159   ← floored at 1/(n_perm+1)
  fwer_threshold = float(np.quantile(null_max, 1.0 - alpha)) # :160
  fwer_sig       = abs_obs > fwer_threshold                  # :161  ← never touches p_raw
  fdr            = np.minimum(1.0, exp_v / np.maximum(r_obs, 1))  # :165 ← never touches p_raw
  ```
  The `1/(n_perm+1)` floor binds **only** `p_raw`, which is reachable only through the `corr == "raw"`
  branch of `_gs_sig_mask` (`napari_explorer.py:313-314`). At `n_perm=200, α=0.001` (both spin-box minima
  — `group_stats_panel.py:187-190`, ranges `(200, 500000)` and `(0.001, 0.5)`) the FWER threshold is an
  order statistic estimated from ~0.2 draws: wildly unstable, but **rejection is possible**. F1 therefore
  splits three ways (§1C, §4 Phase 2.5):
  - **refuse**, `correction == "raw"` only: when `1/(n_perm+1) > alpha`, the Raw-p path cannot reject at
    all. That is arithmetic, and it is a refusal.
  - **refuse**, any correction, from the *exhaustive* null: when the number of distinct relabelings `G`
    satisfies `alpha < 1/G`. Mechanism, stated precisely so the implementer can defend it: the null
    distribution of `max|T|` is supported on at most `G` atoms; rejection requires `|obs|` to exceed the
    `⌈(1-α)G⌉`-th atom; if `α < 1/G` that is the **largest** atom, and the observed labelling is itself one
    of the `G`, so `abs_obs > threshold` cannot hold. Rejection is impossible at any `n_perm`. This is the
    3-vs-3-wells case, and it also binds at tiny cell counts.
  - **warn**, otherwise: Monte-Carlo threshold variance when `n_perm < 10 / alpha`.
- **F2 — the two panels have drifted in *offerings*.** Group Stats offers a Fluorescence-Gate grouping
  mode and a preprocessing-sensitivity arm; Ask's Compare template offers neither. Ask offers TOST
  equivalence and nuclear-vs-cytoplasm; Group Stats offers neither. They call the same `permutation_test`
  with the same `seed=0`, so today they agree numerically — but nothing enforces it
  (`group_stats_panel.py:393-429` vs `ask_panel.py:254-271`). **This is a presentation divergence.** The
  *computation* divergence is what matters and it closes the moment both go through one constructor;
  unifying the *controls* is explicitly dropped (§6, R-4).

### What landed on `main` under v1, and what it means for this plan

`77d4ef0` added `src/raman/analysis/stats_explainer.py` (+ `test_stats_explainer.py`), reworked
`diff_display.py`, and wired a modeless explainer window into both panels
(`group_stats_panel.py:193-204,279-285`; the same idiom in `ask_panel.py`). Consequences:

1. **Reviewer A's blocker B3 (branch collision) is RESOLVED.** The branch is merged; there is no
   three-way merge to inherit.
2. `build_group_stats_widget` grew from 444 → **479** lines and `_AskPanel._build` from 265 → **282**.
   Neither is near the ceiling, but the panels are now *more* closure-heavy, which strengthens the case
   for dropping declarative control rendering (§6, R-4).
3. **`napari_explorer.py:main` measures exactly 796 lines, and `MAX_FN_LINES = 796`**
   (`src/test_codebase_metrics.py:17`, gate at `:279-283`). Measured on `9bd0747` with the same AST method
   the gate uses (`_longest_fn`, `:255`). **Any line added to `main()` fails CI.** Phases 2 and 4 touch
   `_gs_sig_mask` and the two delegators (`napari_explorer.py:310-314`, `:719`, `:723`) which are *outside*
   `main()` — keep it that way. This is a standing hazard, not a deliverable.
4. Baseline suite size on `9bd0747`: **2350 tests collected** (`python -m pytest src --collect-only -q`).
   Every phase below states its expected delta.

---

## Part 1 — Design

Three objects, one new layer (v1 had four; `RunSpec` is cut — §6, R-1):

```
band_results ──► analysis_ingest.build_art_from_merged(BuildRecipe) ──► art / RamanDataset
                     [choke-point: exclusion, spike policy, frozen-labels, validate]
                                           │
                                           ▼
                         prepared.prepare_arms(dataset, policies, …)
                     [ONE prepared-data contract: PreparedData per arm, shared rows]
                                           │
                                           ▼
                        stats_engine.run(TestSpec, arms) -> TestResult
                     [statistic × null × correction, from the registry, calibrated]
```

`BuildRecipe` answers *"what data exists"*. `PreparationPolicy` answers *"how was it made analysable"*.
`TestSpec` answers *"what question was asked of it, how"*.

---

### 1A. ONE prepared-data contract — `src/raman/analysis/prepared.py`

**Principle (copied from `BuildRecipe`): completeness by construction.** To make an analysis use a new
preparation input you must add it to `PreparationPolicy`, which automatically enters the policy token,
which is stored on every result.

**Preprocessing config is NOT re-declared here.** v1 spelled out `crop / despike / despike_threshold /
baseline / baseline_params / denoise / normalize` as policy fields — a *second source of truth* for
exactly the config `BuildRecipe.preprocess_config` (`build_recipe.py:108`) already captures verbatim from
`RamanPreprocessor.get_params()` (`preprocess.py:177-194`) via `_preprocess_config_of`
(`build_recipe.py:155`). That is the defect class this plan exists to eliminate, and v1's own
`assert policy == policy_from_preprocessor(...)` was the tell. **v2 embeds the config verbatim.**
(Reviewer B, C7/I4. Note the accessor is `get_params()`, sklearn-style — not `.params`.)

```python
# src/raman/analysis/prepared.py

STATS_ENGINE_VERSION = "stats-engine-1"   # ONE version stamp for this whole layer; test_spec imports it

@dataclass(frozen=True)
class PreparationPolicy:
    """Everything that turns stored per-cell data into an analysis matrix, declared as data.

    `arm` is a LABEL, not a switch. The behaviour is entirely in `source` + `preprocess_config`.
    """
    arm: str                  # "preprocessed" | "raw" | "variant:arpls_no_l2" | …  (label only)
    source: str               # "X" (art['spectra']) | "X_raw" (art['spectra_raw']) | "recompute"
    preprocess_config: tuple  # VERBATIM BuildRecipe.preprocess_config — the sorted
                              # ((k, v), …) of RamanPreprocessor.get_params(). Empty () for
                              # source="X_raw" (no preprocessing was applied). For "recompute"
                              # it is the VARIANT preprocessor's own get_params().
    crop: tuple | None        # (lo_cm1, hi_cm1) actually applied, or None. Kept SEPARATELY from
                              # preprocess_config because the raw arm is cropped by
                              # searchsorted WITHOUT a preprocessor — the crop is real for that
                              # arm and must be in its token, and there is no config to read it
                              # from. For source="X" it is DERIVED from preprocess_config
                              # (crop_range) and asserted equal, never independently supplied.
    spike_policy: str         # analysis_ingest.SPIKE_POLICY_ID (:44) — the exclusion RULE's identity
    n_points_available: int   # how many cells had per-point spectra when the art was built.
                              # ZERO means spike_policy could not be applied (see below).
    background: str           # "measured_blank" | "none"
    aggregation: str          # "preprocess_of_mean" | "mean_of_preprocess"   (REG #1)
    contract_version: str = STATS_ENGINE_VERSION

    def token(self) -> str:   # f"{arm}:{sha256(canonical_json(asdict(self)))[:16]}"
        ...
```

Eight fields, not fifteen; no synchronisation surface with the preprocessor.

**Why each non-obvious field is there:**

- **`aggregation`** — REG #1 (`docs/superpowers/planning-gaps-and-decisions.md:107`, still `HERB`) is the
  `preprocess(mean)` vs `mean(preprocess)` A/B. This plan does **not** decide it. It makes it
  *expressible*: two policies differing in one field, one `TestSpec` naming both arms, the answer recorded
  on the result. It converts an untracked inconsistency — `analysis_ingest` uses `preprocess(mean)`
  (`:317`, `fit_transform(means_raw, …)`); `nucleus_points.paired_cell_deltas` (`imaging/nucleus_points.py:52`)
  consumes already-preprocessed points, i.e. `mean(preprocess)` — into a declared, hashed difference.
  **This remains the single highest-value thing the contract buys**, and both reviewers agreed.
- **`spike_policy`** — already a `BuildRecipe` field (`build_recipe.py:114`); it belongs here too because
  the raw arm's exclusion is a *preparation* decision.
- **`n_points_available`** — **the token would otherwise lie.** `spike_excluded_means` is a strict no-op
  when `point_spectra` is absent; its own docstring names the case: *"a cell with none — a
  legacy/rehydrated result — is absent, and no exclusion is possible for it"* (`analysis_ingest.py:72-74`).
  Stamping `spike_policy = SPIKE_POLICY_ID` on such an art asserts a policy that could not be applied.
  `n_points_available == 0` makes the token honest and distinct. (Reviewer A, I1.) Source it from
  `len(art["point_spectra"] or {})` at prepare time.

**Deliberately NOT in the policy at Phase 1:** `grid` / `grid_max_residual_cm1`. Both reviewers
independently said to drop them (A/D2, B). A reserved field with exactly one legal value buys nothing —
`contract_version` exists precisely so fields can be added — and reserving it now means bumping the
version and invalidating every token minted in between once the canonical-grid design firms up. They
arrive with the pooling work, not here. (§6 records this as *applied*, not rejected.)

```python
@dataclass(frozen=True)
class PreparedData:
    X: np.ndarray            # (n_rows, n_wn) FLOAT64 — THE analysis matrix
    wn: np.ndarray           # (n_wn,) float64
    ids: np.ndarray          # (n_rows,) int64 — obs names, row-aligned to X
    row_meta: dict           # {"round_id","batch_id","well_id","experiment_id"} → (n_rows,) or scalar
    policy: PreparationPolicy
    excluded_points: dict    # {cid: (sub, …)} — the cosmic-ray audit for THIS matrix
    n_rows_in: int           # rows this arm had BEFORE the shared intersection
    dropped_ids: tuple       # ids removed by the shared intersection, sorted
    source_signature: str    # the art's BuildRecipe.signature() it came from

    def token(self) -> str:
        """sha256 over (source_signature, policy.token(), ids-digest, wn-digest).

        Deliberately NOT over X's bytes: X is a pure function of those four, so hashing the
        matrix would be ~11 MB of sha256 per run to learn nothing new — the same argument
        BuildRecipe makes for its pre-computed cheap tokens (build_recipe.py:116-133)."""
```

**`X` is float64.** Every current consumer promotes at its boundary anyway (`group_stats.py:230` takes
`np.asarray(..., dtype=float)`; `correlation.py:68`; `results_window.py:182` widens for PCA). Resident
cost for one well, **both arms simultaneously**: `2044 × 668 × 8` = 10.9 MB preprocessed + `2044 × 1024 × 8`
= 16.7 MB raw ≈ **28 MB**. That is negligible against the ~1.5 GB session bundle. (Reviewer A's C3
correctly caught that v1's 330 MB figure contradicted its own float64 declaration; the figure was a
*pooled 24-well* number belonging to a section this revision cuts — see §6, R-2.)

**The two entry points. Panels call only the second.**

```python
def prepare(dataset: RamanDataset, policy: PreparationPolicy, *,
            cell_ids=None) -> PreparedData:
    """Produce the analysis matrix for ONE arm. `cell_ids` subsets and ORDERS rows by an
    id-join and RAISES on a miss — never mispair; this is the rule coprimary.py:78-79
    already enforces, promoted to the contract."""

def prepare_arms(dataset: RamanDataset, policies: Sequence[PreparationPolicy], *,
                 cell_ids=None, primary: Sequence[str] = ("preprocessed", "raw")
                 ) -> dict[str, PreparedData]:
    """Prepare several arms over the SAME rows. THE co-primary assembly point.

    The finite-row mask is the INTERSECTION across the PRIMARY arms, computed once and
    applied to ALL arms, so they are on identical cells by construction. Returns
    {policy.arm: PreparedData}; every value has the same `ids`.

    An arm whose source is unavailable (dataset.X_raw is None on a rehydrated session) is
    OMITTED from the returned dict — it is not an error. Callers must treat a missing arm
    exactly as today's `if br is not None` guard does."""
```

**How each arm is produced (all through `prepare`):**

| `policy.source` | Implementation |
|---|---|
| `"X"` | `dataset.X` (widened to float64), `dataset.wn`. Derives `crop` from `policy.preprocess_config["crop_range"]` and **asserts** it matches the actual `wn` span. Refuses a policy/art mismatch rather than silently reporting the wrong policy. |
| `"X_raw"` | `dataset.X_raw[:, kept]`, `dataset.wn_raw[kept]` where `kept` is `searchsorted`-derived from `policy.crop`, **and then asserted** `np.array_equal(dataset.wn_raw[kept], dataset.wn)`. A *checked* derivation, not a trusted one. Reviewer B verified this assertion holds exactly, because both axes descend from the same float64 array (`analysis_ingest.py:394` stores `wn_raw` as `dtype=float`). |
| `"recompute"` | `variant_preprocessor.fit_transform(dataset.X_raw, dataset.wn_raw)` — the sensitivity arm, unchanged in behaviour but now policy-declared. |

**What this deletes.** `coprimary.raw_coprimary_matrix` becomes a thin shim delegating to
`prepare(..., source="X_raw")` (Phase 1), the three *co-primary* panel callers migrate (Phase 1), the
band-assignments caller migrates (Phase 4), and only then is the module deleted (Phase 4). Three of the
four `st["background_spectrum"]` reads disappear from the analysis path; **the fourth
(`band_assignments_panel.py:304`) disappears in Phase 4 with the same migration.** The `spike_threshold`
default-drift tripwire becomes unnecessary because the exclusion happened at the choke-point and its
identity rides in `policy.spike_policy` + `policy.n_points_available`.

**Behaviour changes this introduces — each needs a `RESEARCH_NOTEBOOK.md` methods note:**

1. **The raw arm becomes `X_raw`-sourced, i.e. float32-stored.** `X_raw` is stored float32
   (`analysis_ingest.py:38`, `:284`); `br.spectra` is float64. **This changes published numbers whether or
   not the significance masks happen to match**, so a methods note is required unconditionally.
   The float32 gate is **G-B** (§3C).
2. **Shared row-dropping.** Arms may report a *smaller* common n than one of them did alone. Keep the
   intersection — but **report `n_by_arm` AND `n_intersect`, and name `dropped_ids` in the caption.**
   The methodological point (Reviewer B, I7, and it is a good one): the NaN sources are in the
   *preprocessed* arm (arPLS non-convergence, L2 of a null spectrum); the raw arm has none. **Intersecting
   therefore makes the RAW arm's sample preprocessing-dependent — in the arm whose whole purpose is to be
   preprocessing-independent.** That is a methodological decision, not a bug fix, and the notebook entry
   must say so and defend it (co-primary comparability is worth the dependence; the alternative — two
   different samples labelled "the same cells" — is worse and is what ships today).
3. **The raw arm becomes round-view-aware by construction.** `explore_window.py:1569-1570` applies
   `apply_round_view` and `:1592-1594` copies the *filtered* `spectra_raw`/`point_spectra_raw`/`wn_raw`
   onto the analysis-facing `self._art`, while `raw_coprimary_matrix` reads unfiltered `br`. They agree
   today only because callers pass filtered ids.
4. **The sensitivity arm's row rule, decided.** v1 left it open; Reviewer A (I4) correctly flagged it.
   `sensitivity` runs on the *uncropped* raw (`group_stats_panel.py:425-427` passes `_raw_full`), so a
   non-finite value outside the crop drops a row for the variants but for neither primary arm.
   **Decision: the shared mask is computed on the PRIMARY arms only; the sensitivity arm is subset to
   those same rows; each variant's `(n_a + n_b)` from its `PermResult` is compared to `n_intersect` and any
   shortfall is reported per variant as `n_dropped`.** Reasoning: a robustness check that silently uses a
   different sample is the same defect being fixed one layer up; and this is cheap — `permutation_test`
   already drops internally (`:320-323`) and already reports `n_a`/`n_b`, so this is a *report*, not a
   change to the statistics.

---

### 1B. `TestSpec` — `src/raman/analysis/test_spec.py`

Modelled directly on `BuildRecipe` (`build_recipe.py`), including its two proven mechanisms: a
`signature()` over canonical sorted-key JSON (`:116-133`), and a **static symtable purity guard**
(`test_build_recipe_purity.py`) that structurally forbids the runner from reaching outside the spec.

**There is no `RunSpec` base class.** v1 proposed one shared with a future `MLRunSpec`. Cut — see §6, R-1.
The genuinely shared piece is `unit_for(scope)`, shipped as a standalone function (Phase 5.1).

```python
from raman.analysis.prepared import STATS_ENGINE_VERSION   # ONE stamp, imported not redefined

@dataclass(frozen=True)
class TestSpec:
    # --- the question ---
    question: str        # question_map key: "two_group_difference" | "two_group_equivalence"
                         # | "paired_region_difference" | "paired_region_equivalence"
                         # | "continuous_association"
    grouping: tuple      # canonical: (("kind","named_groups"),("a","Live"),("b","Dead"))
                         #        or (("kind","fl_gate"),("a","FL-"),("b","FL+"))
                         #        or (("kind","continuous"),("variable","Storage days"))
    tail: str            # "two_sided" | "increase" | "decrease"

    # --- how it is tested ---
    statistic: str       # stat_registry key: "welch_t" | "studentized_sign_flip" | "spearman_rho" | …
    null: str            # "label_permutation" | "sign_flip" | "pairing_permutation" | "bootstrap"
    correction: str      # "maxstat_fwer" | "perm_fdr" | "raw"
    alpha: float
    n_perm: int
    n_boot: int
    seed: int
    margin: tuple | None # TOST only: (("kind","cohens_d"),("value",0.2))

    # --- on what data ---
    arms: tuple          # ("preprocessed", "raw") — the CO-PRIMARY declaration, ordered
    policy_tokens: tuple # ((arm, PreparationPolicy.token()), …) sorted
    dataset_tokens: tuple# ((arm, PreparedData.token()), …) sorted — binds the spec to actual matrices
    unit: str            # the exchangeable unit: "cell" | "round" | "well" | "batch"
    unit_reason: str     # why: "single well, single round → cell is the only unit"
    scope: tuple         # (("experiment_id",…),("well_ids",(…)),("round_view",…),("batch_ids",(…)))
    excluded_ids: tuple  # cells excluded that were otherwise in scope

    engine_version: str = STATS_ENGINE_VERSION

    def signature(self) -> str:   # f"{question}:{sha256(canonical_json(payload))}"
```

```python
@dataclass(frozen=True)
class TestResult:
    spec: TestSpec
    per_arm: dict        # {arm: PermResult | EquivResult | CorrResult}
    n_by_arm: dict       # {arm: (n_a, n_b)} — equal by construction after prepare_arms
    n_intersect: int     # rows common to the primary arms
    dropped_ids: tuple   # named, for the caption (see §1A behaviour change 2)
    calibration: dict    # {"record_id","achieved_alpha","ci95","n_rep","seed","commit","measured_at"}
    diagnostics: tuple   # Diagnostic(severity, code, message) — see §1C; NON-dismissible
    computed_at: str
    git_commit: str
```

**Why the spec carries `dataset_tokens` as well as `policy_tokens`.** The policy says *how* the matrix was
made; the dataset token says *which* matrix it was (it folds in `source_signature`, i.e. the
`BuildRecipe.signature()`). With both, a stored result answers "was this computed on the same data as that
other result?" without re-deriving anything.

**`run` must verify its own provenance claim** (Reviewer B, I5 — an excellent catch). The purity guard
proves `run(spec, arms)` reads no globals; nothing proves `spec.dataset_tokens` *describes* `arms`. So the
first statement of `stats_engine.run` is:

```python
assert dict(spec.dataset_tokens) == {a: p.token() for a, p in arms.items()}, (
    "TestSpec.dataset_tokens does not describe the arms passed to run(); the spec's provenance "
    "claim is false. This is the field every cross-result identity comparison rests on.")
```

Without it `dataset_tokens` is a claim, not a fact. Mutation **M13** guards it.

**The purity guard.** `test_test_spec_purity.py`, modelled line-for-line on
`test_build_recipe_purity.py:49-65`, and it **must** reuse that file's `_referenced_globals` recursion
(`:34-46`) — PEP 709 inlines comprehensions into the enclosing scope but a genexpr or lambda keeps its own
child scope, so a global read there is invisible to `get_symbols()`. That blind spot is documented in the
existing guard and copying the guard without the recursion would reintroduce it.

```python
def test_run_takes_only_the_spec_and_the_prepared_arms():
    assert list(inspect.signature(engine.run).parameters) == ["spec", "arms"]

def test_run_reads_no_data_global_outside_allowlist():
    ...   # symtable, recursing into genexpr/lambda child scopes
```

---

### 1C. The statistic registry — `src/raman/analysis/stat_registry.py`

**This section is the most changed part of v2.** v1's `check_compatible` conflated **validity** with
**power**, and tried to evaluate a **data-dependent** condition from a spec-only lookup. Both reviewers
caught it independently; Reviewer B's B5 is the sharpest statement of it. The redesign:

```python
@dataclass(frozen=True)
class Statistic:
    key: str
    compute: Callable      # (X, design) -> (n_wn,) signed observed statistic
    permute: Callable      # (X, design, rng) -> (n_wn,) one null draw of the SAME statistic
    valid_nulls: tuple     # ("label_permutation",) — resampling schemes it is DEFINED under
    scale: str             # "native" | "unitless"
    pivotal: bool          # asymptotically pivotal (studentized)?
    effect: str            # companion native-units effect size: "cohens_d" | "rank_biserial" | …
    citation: str
    notes: str

@dataclass(frozen=True)
class Correction:
    key: str
    family_max: bool       # takes a MAXIMUM over the wavenumber family (maxstat_fwer: True)
    apply: Callable

@dataclass(frozen=True)
class Diagnostic:
    severity: str          # "refuse" | "warn" | "note"
    code: str              # stable machine key, e.g. "max_attainment_low"
    message: str           # operator-facing prose, with the actual numbers in it
```

**The rule, restated correctly.** Three severities, and only one of them stops the run:

```python
def check_compatible(statistic: str, correction: str, null: str, *,
                     prepared: PreparedData | None = None,
                     design=None, alpha: float | None = None,
                     n_perm: int | None = None,
                     n_units: tuple | None = None) -> tuple[Diagnostic, ...]:
    """Return diagnostics. NEVER raises. `check_or_raise(...)` is a thin wrapper that raises
    StatSpecError iff any diagnostic has severity == "refuse"."""
```

**`refuse` — genuinely impossible. Four cases, and only four:**

| code | condition | why it is impossible |
|---|---|---|
| `null_undefined_for_statistic` | `null not in stat.valid_nulls` | e.g. you cannot sign-flip a two-independent-group label design; the statistic has no null draw under that scheme. |
| `margin_missing` | `question.needs_margin and margin is None` | TOST has no test without a margin. |
| `raw_p_floor_above_alpha` | `correction == "raw"` and `1/(n_perm+1) > alpha` | `p_raw` is floored at `1/(n_perm+1)` (`group_stats.py:159`); no wavenumber can ever satisfy `p_raw < alpha`. **Refuses only the `raw` correction** — this is F1 done correctly. |
| `alpha_below_attainable_floor` | `n_units` known and `alpha < 1 / G` where `G` = distinct relabelings | exhaustive-null granularity; the mechanism is spelled out in Part 0 F1. Needs `n_units`, so it fires wherever the unit is resolved (Phase 5.2 wires the well/round unit; it is live at the cell level from Phase 2). |

**`warn` — valid, but degraded. The interesting ones:**

| code | condition | message content |
|---|---|---|
| `max_attainment_low` | `corr.family_max` and the calibration record's `max_attainment_fraction` for `(statistic, null, data-shape)` is below `MAX_ATTAINMENT_WARN = 0.25` | *"…the per-permutation maximum is attained at only X of N wavenumbers, so the FWER threshold is set by the loudest bands and the quiet fingerprint region is effectively unreachable. This costs POWER, not error control — the test remains valid."* Includes the measured numbers. |
| `janssen_unbalanced_heteroscedastic` | `statistic` is non-pivotal, `null == "label_permutation"`, **and** computed from `prepared`: `abs(n_a/N − 0.5) > 0.05` **and** `sd_ratio` outside `[0.9, 1.1]` | the anti-conservatism condition, with the *actual* n and SD ratio in the message. |
| `monte_carlo_threshold_variance` | `n_perm < 10 / alpha` | *"the FWER threshold is the (1−α) quantile of `n_perm` draws, i.e. estimated from ~`n_perm·α` observations."* |
| `single_batch` | `n_batches <= 1` | see below. |

**Why `max_attainment_low` is a measurement, not a category (Reviewer B, I1 — the single highest-value
change in either review, and it is adopted).** The notebook already computed the right statistic: *what
fraction of the family ever attains the per-permutation maximum* — 92–100 of 668 for `|delta|` versus
essentially the whole family for `|t|` (`RESEARCH_NOTEBOOK.md:1112-1116`). The calibration harness runs
the null anyway, so it records `max_attainment_fraction` per `(statistic, null, generator)` for free, and
the warning gates on the measurement. This (a) is honest that the issue is power, (b) **resolves v1's open
uncertainty about `spearman_rho` under ties automatically** — ρ is bounded so it is not scale-hijacked, but
it is not variance-homogeneous either under heavy tie structure, and the measurement answers that instead
of the plan guessing — and (c) survives statistics nobody has thought of yet.

**Why the Janssen check takes `prepared` (Reviewer B, I2).** `mean_diff + label_permutation` is exact
under strict exchangeability; it fails only under the equal-means null with unequal n **and** unequal
variance (`group_stats.py:250` and the docstring around `:278-304` state this; the full derivation is now
in `docs/methods/unequal-group-sizes-and-studentized-permutation.md`). A registry lookup keyed on
`(statistic, correction, null)` cannot evaluate that; it would be simultaneously over-strict and
under-strict. Passing `prepared` makes the rule what it actually is, and lets the message carry the real
numbers.

**`note` — informational, still recorded on the result:**

- `uncorrected_family` — TOST is per-wavenumber and uncorrected (`ask_panel` already says so in prose).
- `raw_p_floor` — under `correction == "raw"`, the attainable p-floor is `1/(n_perm+1)`, stated even when
  it is below α.

**Initial registry contents:**

| key | scale | pivotal | valid nulls | notes |
|---|---|---|---|---|
| `welch_t` | unitless | yes | `label_permutation` | today's `permutation_test` (`group_stats.py:230`, `_welch_t` at `:216`) |
| `studentized_sign_flip` | unitless | yes | `sign_flip` | **the Phase-S replacement**: `mean / (sd/√n)` per wavenumber, both recomputed per sign draw |
| `sign_flip_mean` | native | no | `sign_flip` | today's `paired_permutation_test` (`:649`). Registered because it **ships** and its calibration record is the evidence for changing it — not registered in order to be refused. |
| `spearman_rho` | unitless | rank-based, bounded | `pairing_permutation` | `correlation.py:66` |
| `tost_ci` | native | n/a | `bootstrap` | `equivalence_test` (`:404`) — per-wn, uncorrected by design |
| `paired_tost_ci` | native | n/a | `bootstrap` | `paired_equivalence_test` (`:482`) |

**`mean_diff` is NOT registered.** v1 proposed registering the superseded two-group statistic purely so
the registry could refuse it; Reviewer A (D3) argued against, and there is an even stronger reason than
the one given: **there is no implementation to point at.** `permutation_test` has no statistic parameter
(`:230`), so registering `mean_diff` would mean *writing the bad statistic* in order to reject it. The
regression is already structurally impossible in two independent ways — no parameter to flip, and
`test_group_stats.py:126` asserts `fwer_mean > 2.0 * alpha`, which goes RED on any revert. The executable
explanation lives in the era table (§2). **Decision: do not register.**

---

### 1D. Calibration as a standing test category — `src/raman/analysis/calibration/`

```
src/raman/analysis/calibration/
    __init__.py
    generators.py        # H0-true and H1 data generators
    harness.py           # measure_error_rate(...) -> CalibrationMeasurement ; CLI with --only
    records.json         # COMMITTED full-size measurements (the durable evidence)
    test_calibration.py  # @pytest.mark.calibration — CI-sized sentinels
    test_records.py      # completeness + staleness of records.json (fast, always runs)
```

**Generators**, parameterised from measurement not invention:

```python
def h0_two_group(n_a=1908, n_b=136, sd_ratio=1.2278, n_wn=668, rho_wn=0.0, seed=0)
def h0_paired(n_cells, n_wn, sd_profile, seed=0)        # sign-symmetric differences
def h0_continuous(n, n_wn, x_dist, seed=0)              # x independent of every spectrum
def h1_planted(base_generator, bands, effect_size, seed=0)
def h0_from_real_shape(art_fixture, seed=0)             # permute labels on REAL spectra: the null is
                                                        # true by construction, the covariance is real
```

`h0_from_real_shape` matters most: the correlation structure of 668 wavenumbers is what makes the
family-wise rate collapse toward the per-test rate (`RESEARCH_NOTEBOOK.md:1033-1034`, 0.1050 vs 0.1617 for
the mean difference; 0.0575 vs 0.0483 studentized). A Gaussian generator with `rho_wn=0` measures the
wrong regime. Note the group sizes to use are **1908 vs 136**, the pinned calibration numbers; the
notebook (`:872-882`) records a genuine unresolved discrepancy with a 1914-vs-136 reconstruction and
recommends persisting the named group map. Use 1908 and cite the note.

**The harness — and it carries a seed** (Reviewer B, C8: "a durable scientific evidence record you cannot
re-run bit-for-bit is not evidence"):

```python
@dataclass(frozen=True)
class CalibrationMeasurement:
    spec_key: str                 # f"{statistic}|{null}|{correction}|{tail}"
    nominal_alpha: float
    achieved_alpha: float
    ci95: tuple                   # Clopper-Pearson on n_rep binomial trials
    n_rep: int
    n_perm: int
    seed: int                     # ← ADDED in v2; the ONLY thing that makes the record re-runnable
    generator: str
    generator_params: tuple
    max_attainment_fraction: float  # ← ADDED in v2; drives the max_attainment_low warning (§1C)
    power_at_planted: float
    pinned_ast_hashes: tuple      # ((callable_qualname, hash), …) — see the staleness pin below
    measured_at: str
    commit: str
    runtime_s: float

def measure_error_rate(spec, generator, n_rep, *, seed: int, planted=None) -> CalibrationMeasurement
```

**Two assertions per registered test, not one.** A test that never rejects passes any type-I check. Every
entry asserts **both**:

1. **Size.** `achieved_alpha <= nominal_alpha` within the Clopper–Pearson upper bound at `n_rep`.
   One-sided: conservative is acceptable and should be *reported*, not failed; anti-conservative is the defect.
2. **Non-triviality.** `power_at_planted >= floor` on an `h1_planted` generator with an effect the
   operator would care about.

**Equivalence (TOST) calibrates the other error, and the generator must account for an ESTIMATED margin**
(Reviewer B, I6 — verified: `equivalence_test` computes `marg = float(margin) * pooled_sd` from the
*sample* at `group_stats.py:459-462`). A naive "plant a difference exactly at the margin" generator
therefore aims at a **random** target and measures a different procedure than the app runs. Specify:

- plant `Δ = margin × TRUE pooled SD` (known to the generator);
- test against the app's **estimated** margin, unchanged;
- report **two** numbers: the achieved equivalence-declaration rate (must be ≤ α) **and** the sampling SD
  of the estimated margin, so a failure can be attributed to bootstrap under-coverage versus
  margin-estimation noise.

**FDR calibrates the realized FDR.** Under a configured mixture (90% true nulls, 10% planted), assert
`E[V / max(R,1)] <= alpha`. `perm_fdr` has no test of this today.

**Two tiers, and this is what makes it sustainable:**

- **`records.json` — full-size, committed.** `n_rep = 500`, `n_perm = 500`, real-shape generator.
  Reviewer B (I8) is right that `n_rep = 2000` is unaffordable and unnecessary: Clopper–Pearson at
  `n_rep=500`, `p̂≈0.05` gives roughly `[0.033, 0.073]` — a half-width of ~0.02, ample to separate 0.05
  from 0.09, which **is the decision being made**.
  **Measured budget, from the notebook's own timing** (`RESEARCH_NOTEBOOK.md:1130`: 0.44 s per 50
  permutations at 2044×668 ⇒ ~8.8 ms/perm): one replicate at `n_perm=500` ≈ **4.4 s**; `n_rep=500` ≈
  **37 min per combination**; six registered combinations ≈ **3.7 h**. That is an overnight/lunch job, not
  a 24 h one. **The harness must print its own measured `runtime_s`, and the first real run must correct
  this estimate in the notebook.**
- **`test_calibration.py` — CI-sized sentinels.** `@pytest.mark.calibration`, target ≤ 60 s total,
  synthetic generators, `n_rep = 200`, asserting loosely (`achieved < 1.8 × nominal`, the tolerance
  already chosen at `test_group_stats.py:158`) — enough to catch a broken statistic, not enough to be flaky.
- **`test_records.py` — fast, always runs.** Asserts:
  - every `(statistic, null, correction, tail)` reachable through `question_map` has a record;
  - every record's `achieved_alpha` upper CI bound ≤ its `nominal_alpha`;
  - **no record is stale**, per the pin below.

**The staleness pin — per-callable, docstring-stripped.** v1 pinned *module* AST hashes for
`stat_registry.py` / `group_stats.py` / `correlation.py`. Reviewer B (B4/C6) is right on both counts:
the cited precedent (`docs/superpowers/specs/2026-07-20-m4-swap-cost-measurement-and-rescope.md:120-123`,
guard G1) pins **named functions** (`build_art_from_merged` + `RamanPreprocessor.transform/fit_transform`),
and `ast` retains docstrings as `Constant` nodes inside `Expr` statements — so in a repo where every
function carries a long docstring that is edited constantly, a module pin fires on prose edits. Specify:

```python
def pinned_hash(func) -> str:
    """sha256 of ast.dump(tree, annotate_fields=True, include_attributes=False) over the
    function's own source, after removing a leading Expr(Constant(str)) docstring node from
    EVERY FunctionDef / AsyncFunctionDef / ClassDef body in it.

    include_attributes=False drops lineno/col_offset so moving the function does not fire.
    Docstring stripping means a prose edit does not fire. A change to a single character of
    EXECUTABLE code does fire — that is the point."""
```

**Pin exactly these callables**, and nothing else:
- every `Statistic.compute` and `Statistic.permute` registered in `stat_registry.REGISTRY`;
- every `Correction.apply`;
- `group_stats._finalize` (`:140`) — shared by both permutation tests;
- `group_stats._percentile_ci` (`:184`) and `_bootstrap_delta_ci` (`:192`) / `_bootstrap_paired_ci` (`:206`)
  — shared by both TOST arms.

A record stores the hashes it was measured under (`pinned_ast_hashes`) and is stale iff any pinned hash it
names has moved. **Consequence, stated honestly rather than hidden:** editing one statistic re-measures one
record (~37 min); editing `_finalize` re-measures all of them (~3.7 h). That is the correct price for
changing the shared correction machinery, and it is precisely why `_finalize` should not be edited
casually. The harness's `--only <spec_key>` flag makes the one-record case cheap.

**That third file is the actual answer to defect 4.** Adding a statistic without a calibration record
fails CI. Editing a statistic's *code* without re-measuring fails CI. Neither can happen silently, which is
exactly what happened for over a year.

**Reporting.** `TestResult.calibration` carries the record for the spec that produced it, so a saved
result states its own achieved error rate. A caption can say *"max-stat FWER, nominal α = 0.05, measured
achieved α = 0.048 (95% CI 0.033–0.073, n_rep = 500, seed 0, commit `abc1234`)"*. No current result can
make that claim.

---

### 1E. ONE question-type → test mapping — `src/raman/analysis/question_map.py`

```python
@dataclass(frozen=True)
class QuestionType:
    key: str
    label: str                  # operator-facing: "Is there a difference between two groups?"
    default_statistic: str
    allowed_statistics: tuple
    default_null: str
    allowed_corrections: tuple
    default_arms: tuple         # ("preprocessed", "raw") — but see paired_region_* below
    grouping_kinds: tuple       # ("named_groups", "fl_gate")
    needs_margin: bool

QUESTION_TYPES: dict[str, QuestionType] = {...}

def spec_for(question, *, grouping, arms, alpha, n_perm, n_boot, seed, tail,
             scope, unit, unit_reason, excluded_ids, policy_tokens, dataset_tokens,
             statistic=None, correction=None, margin=None, prepared=None) -> tuple[TestSpec, tuple]:
    """THE single constructor. Validates against the QuestionType, resolves defaults, calls
    stat_registry.check_compatible(..., prepared=prepared) and RAISES on any "refuse"
    diagnostic. Returns (spec, diagnostics) — the non-refusing diagnostics ride onto
    TestResult.diagnostics. Both panels use this; neither constructs a TestSpec directly."""
```

`QuestionType.interpretation` is **not** a field: `src/raman/analysis/ask_summary.py` already owns
interpretation text and a second key space for it would rot (Reviewer B). Likewise `unit_rule` is not a
field — `unit_for(scope)` (Phase 5.1) is one function with one doctrine.

**The two anti-drift guards, which are the whole point of this piece:**

```python
def test_group_stats_and_ask_produce_identical_specs_for_the_same_question():
    """Drive both panels headlessly with the same inputs (named groups A/B, N=5000, alpha=0.05,
    FWER) and assert spec_gs.signature() == spec_ask.signature()."""

def test_no_panel_constructs_a_TestSpec_directly():
    """AST over group_stats_panel.py + ask_panel.py + band_assignments_panel.py: a Call whose
    func resolves to the name `TestSpec` must not appear; the only constructor is
    question_map.spec_for. Mirrors test_build_recipe_purity's static approach."""
```

**`default_arms` is per-question, and `paired_region_*` is the exception.** `paired_region_difference` /
`paired_region_equivalence` have `default_arms = ("preprocessed",)`. This is not a shortcut — see the
Blocker-1 resolution in §4 Phase 0/Phase 6.

---

## Part 2 — Migration: landing this without invalidating archived results

**Non-negotiable: no archived result is rewritten, re-signed, or reinterpreted.**

### 2A. Where results live today

**Three** persisted result payloads, not two (Reviewer B, C2):
`AnalysisState.group_stats_result` (`src/raman/core/app_state.py:169`),
`AnalysisState.field_reconstruction_result` (`:170`), and `AnalysisState.ask_results` (`:171`) — all three
in `SAVABLE_KEYS` (`:27`, listed at `:33`), round-tripped by `AnalysisState.to_dict` (`:192-199`) /
`from_dict` (`:203-210`) — **not** `to_persisted`/`from_persisted`, which do not exist (Reviewer B, C1) —
and bundled/restored by `targeting_session.py:195,199,203` and `:503-507`.

`field_reconstruction_result` is **explicitly out of scope**: it is a kriging field reconstruction, not a
per-wavenumber hypothesis test, and it has no statistic/correction/α to declare. State the exclusion so a
later reader does not think it was forgotten.

Each Group-Stats / Ask payload already carries a `params` block with `preprocessing`, `grouping`,
`correction`, `n_perm`, `alpha`, `git_commit` (`group_stats_panel.py:602`; `ask_panel.py:936,982,1017,1053,1095`),
`saved_at`, and (since 2026-07-21) `stat_kind` / `t_stat` / `degenerate_wn` / `n_floored`.

### 2B. The mechanism — an era table and a banner. Nothing more.

v1 specified an era table **plus** `legacy_spec_from_payload` reconstructing a partial `TestSpec` with
`UNKNOWN` sentinels **plus** a provenance strip. Reviewer A (D4) argued the whole block is a
fully-specified migration for a population the notebook has already told the operator to discard.
**Partially applied.** The reasoning for keeping *some* of it: the honesty mechanism has real value and
costs almost nothing; the *reconstruction* has no consumer.

**Decision:**
- **KEEP** a committed era table and a ~20-line `era_for_commit(sha) -> str`.
- **KEEP** the banner: a loaded legacy payload renders its era's text.
- **CUT** `legacy_spec_from_payload`, the `UNKNOWN` sentinel, and `stats_results_view`. A reconstructed
  spec that is 70% `UNKNOWN` has no consumer, and building one is how a *fabricated* provenance record
  gets born.

New committed file: **`docs/superpowers/specs/2026-07-21-stats-semantics-eras.md`**

| Era | Commit range | Two-group statistic | RAW arm despiking | Max-stat FWER calibration |
|---|---|---|---|---|
| `pre-1.a` | … → `cba9599^` | mean difference (native scale) | none | measured 0.1050 @ nominal 0.05 (`RESEARCH_NOTEBOOK.md:1033`) |
| `pre-1.b` | `cba9599` → `e72c952^` | Welch t | none | 0.0575 @ nominal 0.05 (`:1034`) |
| `pre-1.c` | `e72c952` → (this plan) | Welch t | point-level exclusion | as `pre-1.b`; raw arm now 617 of 668 (`:1101`) |
| `stats-engine-1` | (this plan) → | declared in the spec | declared in the policy | recorded on the result |

`git_commit == "unknown"` (the `except` fallback in the panel save blocks) → `pre-1.unknown` → treated as
the **oldest** era. Failing safe means assuming the worst-known semantics.

### 2C. What the operator sees

- Era `stats-engine-1` → *"Computed 2026-07-22 under stats-engine-1 · Welch t · max-stat FWER, achieved
  α = 0.048 (95% CI 0.033–0.073, n_rep = 500)"*.
- Era `pre-1.c` → *"Computed under superseded semantics (pre-1.c): statistic and preparation match
  current, but achieved α was never measured. Re-run before publishing."*
- Era `pre-1.a` → *"⚠ Computed under superseded semantics (pre-1.a): the two-group statistic was the
  unstudentized mean difference (measured true FWER 0.1050 at nominal 0.05) and the RAW arm was not
  despiked (returned 0 of 668 significant wavenumbers). **Regenerate.**"*

This is the notebook's own standing warning made mechanical instead of a paragraph the operator must
remember to consult.

### 2D. Storage keys

- New key `stats_results: list[dict]`, each `{"spec": {...}, "result": {...}}`, added to `SAVABLE_KEYS`
  (`app_state.py:27,33`), to `AnalysisState` (`:161-171`), and to `to_dict`/`from_dict` (`:192-210`), and
  bundled/restored in `targeting_session.py` alongside the existing three (`:195-203`, `:503-507`).
- `group_stats_result` and `ask_results` become **read-only legacy keys**: still loaded, still round-trip
  on save so an old session re-saved loses nothing, never written to by new code.
- **Test discipline (project rule "test against real AppState").** These are *routed* fields on the real
  `AppState` — `AnalysisState` owns them and `AppState.__setitem__` hooks `SAVABLE_KEYS` at `:570`. Every
  migration test must run against the real `core.app_state.AppState`, not a dict: a routed key cannot be
  popped, only set to `None`, and a plain-dict stand-in would pass a test the real object fails.
- **Dirty-tracking.** `stats_results` is in `SAVABLE_KEYS`, so the `__setitem__` hook marks the session
  dirty for free — but only on a top-level assignment. Appending to the list in place does **not** trip it.
  **Assign a new list**, never `.append`.

### 2E. Deprecation sequence for `coprimary.py`

1. **Phase 1** — `raw_coprimary_matrix` becomes a shim delegating to `prepare(source="X_raw")`, emitting a
   `DeprecationWarning`. **All 19 existing tests in `test_coprimary.py` keep passing unchanged**, including
   the real-`band_09` fixture proofs at `:107`, `:213`, `:288` and the raw-arm behaviour tests at `:173`,
   `:182`, `:189`, `:197`, `:204`. **Those tests are the equivalence gate (G-A)** — if the shim changes any
   of their numbers, the delegation is wrong.
   *Note the shim's signature takes `br`, not a dataset*, so it must build a minimal `RamanDataset` from
   `br` to delegate. That is a deliberate adapter and it is the only place `br.spectra` is still read.
2. **Phase 1.4** — the three co-primary panel callers migrate (`group_stats_panel.py:415`,
   `ask_panel.py:266`, `ask_panel.py:447`).
3. **Phase 4.4** — `band_assignments_panel.py:309` migrates (this needs `_explore_source`, see §4).
4. **Phase 4.5** — module deleted; `test_coprimary.py`'s real-fixture tests move to `test_prepared.py`
   verbatim, retargeted at `prepare`.

---

## Part 3 — Test strategy

Project discipline: failing test first, watched fail for the right reason; **each production change
mutation-verified separately**, one revert at a time, with the exact RED message recorded.

### 3A. Named mutations and their expected RED

No fabricated numbers (Reviewer A, I6 — v1's `2041 != 2044` read as a measurement and was not one).
Where a number is required, it comes from the Phase-0 measurement and is filled in then.

| # | Revert this ONE statement | Expected RED test | Expected message shape |
|---|---|---|---|
| M1 | `prepare_arms` intersects finite rows → back to per-arm dropping | `test_coprimary_arms_have_identical_rows` | `n_by_arm['raw'] != n_by_arm['preprocessed']` on the Phase-0 fixture that exhibits it |
| M2 | `prepare(source="X_raw")` → back to `br.spectra` | `test_raw_arm_reads_the_dataset_not_the_band_results` | dataset-token mismatch, plus a round-view test showing an excluded round's cells reappearing |
| M3 | drop `spike_policy` from `PreparationPolicy` | `test_policy_token_moves_when_the_spike_policy_changes` | two distinct policies hash equal |
| M4 | drop `aggregation` from the policy | `test_policy_token_distinguishes_the_two_aggregation_operators` | as above |
| M5 | remove the `wn_raw[kept] == wn` assertion | `test_crop_derivation_is_checked_not_trusted` | no exception on a deliberately offset axis |
| M6 | drop `n_points_available` from the policy | `test_policy_token_is_honest_on_a_rehydrated_session` | a point-less art and a point-ful art hash equal despite `spike_policy` being inapplicable to one |
| M7 | `check_compatible` returns `warn` where it must `refuse` for `raw` + p-floor | `test_raw_correction_refused_when_p_floor_exceeds_alpha` | `n_perm=200, alpha=0.001, correction="raw"` returns a result |
| M8 | `check_compatible` returns `refuse` for `sign_flip_mean` + `maxstat_fwer` | `test_native_scale_under_maxstat_warns_but_does_not_refuse` | a **valid** paired test is rejected |
| M9 | `era_for_commit` maps an unknown commit to the newest era | `test_unknown_commit_fails_safe_to_the_oldest_era` | banner says current instead of superseded |
| M10 | delete one entry from `records.json` | `test_every_registered_test_has_a_calibration_record` | names the missing `spec_key` |
| M11 | change `_finalize`'s body without re-measuring | `test_calibration_records_are_not_stale` | names the stale record, its `spec_key`, and the moved callable |
| M12 | `pinned_hash` stops stripping docstrings | `test_a_docstring_edit_does_not_invalidate_a_record` | a prose-only edit marks records stale |
| M13 | `stats_engine.run` drops the `dataset_tokens == arms` assertion | `test_run_refuses_a_spec_whose_tokens_do_not_describe_the_arms` | a spec built from arm A runs on arm B |
| M14 | `spec_for` skips `check_compatible` | `test_question_map_refuses_an_illegal_statistic_null_pair` | illegal spec constructed |
| M15 | `min_attainable_p` refusal removed | `test_refuses_an_alpha_below_the_attainable_floor` | 3-vs-3 units at α=0.05 returns a result |
| M16 | Phase S: revert `studentized_sign_flip` to the mean | `test_paired_fwer_is_near_nominal_and_not_max_attainment_starved` | the Phase-0 measured `max_attainment_fraction` collapses |

**Every mutation must be executed and its RED message recorded** — per the project rule that a green suite
can certify a wrong fix, and that a guard must be proven to go RED on the bug it guards.

### 3B. Binding-probe discipline

Per "guards check bindings, not values": every `PreparationPolicy` / `TestSpec` field-sensitivity test uses
**distinct** values, never plausible-but-equal ones. Concretely, in the *same* test: `crop` with
`(370,3100)` **and** `(400,3000)`; `alpha` with `0.05` **and** `0.01`; `seed` with `0` **and** `7`;
`n_points_available` with `0` **and** `2044`; `aggregation` with both operators — so a token that ignores
one field cannot pass because another happened to differ.

### 3C. Real-data equivalence gates (gates, not formalities)

- **G-A (Phase 1 exit).** On the real `band_09` fixture, `prepare(source="X_raw")` reproduces
  `raw_coprimary_matrix`'s output. `test_coprimary.py:107,173,182,189,197,204,213,288` are the existing
  proofs; they must pass against the shim unchanged.
- **G-B (Phase 1 exit) — the float32 question, and its weight is corrected.** Re-run
  `tools/prove_float32_storage.py`'s method for the **raw** arm: compare a float64 `br.spectra`-sourced raw
  arm against the float32 `X_raw`-sourced one on real data, asserting `fwer_sig`/`fdr_sig` bit-identical
  and `delta`/`t_stat` agreeing to ~1e-6 relative.
  **v1 said "if the masks are not identical, Phase 1 stops". That is wrong and Reviewer B is right to say
  so: the fallback's cost is known in advance and trivial.** Widening `spectra_raw` to float64 for one well
  is `2044 × 1024 × 4` extra bytes ≈ **8.4 MB**, not the ~200 MB figure (which was a 24-well pooled number
  belonging to a cut section).
  **Decision, made now so the implementer does not have to stop and ask:** if the masks differ, **widen
  `X_raw` to float64 at the `X_raw` prepare boundary** (not in storage — keep `_STORE_DTYPE` float32 so
  the resident art is unchanged; widen on read, which the preprocessed arm already does at
  `results_window.py:182`), record the measured RSS delta in the notebook, and continue. Phase 1 does not stop.
  **Either way a methods note is mandatory**, because switching the raw arm's source from `br.spectra`
  (float64) to `X_raw` changes published numbers regardless of whether the masks happen to match.
- **G-C (Phase 3 exit).** The `records.json` full-size run via `h0_from_real_shape` for every registered
  combination, with `runtime_s` recorded and the Part-1D budget estimate corrected against it.

### 3D. Suite hygiene

- **Register the `calibration` marker** in `[tool.pytest.ini_options] markers` (`pyproject.toml:105-109`;
  none are defined today). **Do NOT add a global `addopts`** (Reviewer A, C4): the section contains only
  `testpaths = ["src"]`, so adding `addopts = -m "not calibration"` would silently change what *every*
  `pytest <path> -q` invocation runs — including the fast suite this whole discipline depends on. Instead:
  - keep the default suite running everything, and keep `@pytest.mark.calibration` tests **fast** (≤ 60 s total);
  - add an **explicit CI job** (or Make target) `pytest -m calibration src` for the tier, and let developers
    opt out locally with an explicit `-m "not calibration"` when they want to.
- `src/test_codebase_metrics.py`: **`MAX_FN_LINES = 796` (`:17`) and `napari_explorer.py:main` measures
  exactly 796.** Any line added inside `main()` fails `test_longest_function_does_not_grow` (`:279`). The
  functions this plan touches in that file (`_gs_sig_mask` at `:310`, the delegators at `:719`/`:723`) are
  outside `main()` — keep it that way, and **re-run `test_codebase_metrics` after any edit to that file**,
  per the project's metric-gated-functions rule.
  **`MAX_SUBSCRIPTS = 427` (`:203`) is at 424 measured — three of headroom, so it is a hazard.** It is
  *not* a deliverable this work can claim (see §6, R-6).
- `src/test_no_bare_prints.py`: the calibration harness must log via `core.app_logging`, not `print`, even
  though it is test-support. Its CLI may write to stdout only behind an explicit `__main__` guard, matching
  `tools/prove_float32_storage.py`.
- **Goldens.** The GUI save-session fingerprint golden **will** drift (new `stats_results` key). Fold that
  re-bless into a single deliberate commit at the end of Phase 2. Per the operator's golden-discipline
  preference, prefer static proofs + the fast suite over adding new goldens.
- **Boot check.** Per the "boot after construction changes" rule — a construction change can crash the
  panel build (blank napari welcome) and still pass a fully green fast suite — run
  `python -m raman.app.gui_capture --scenario coverage` (`src/raman/app/gui_capture.py:870`) at the end of
  **every phase that touches a panel**: Phases 1, 2, 4, and 5. Not just at the end.
- **Widget wiring must be `getattr`-guarded.** Same rule.

---

## Part 4 — Sequencing, phases, effort

**Order: `0 → S → 1 → 2 → {3, 4} → 5 → 6`.**

This adopts Reviewer B's §6 sequencing argument, which Reviewer A independently reached (§6.3), and which
v1 half-argued and then failed to commit to. The paired-test science fix does **not** wait for the
plumbing.

Effort figures are focused working days for one implementer following the TDD + per-change-mutation
discipline. Reviewer A notes the repo's demonstrated pace on the closest analogue (the whole `BuildRecipe`
dataclass + canonical `signature()` + `from_parts` + memoised tokens + symtable drift-guard +
adversarial-review fixes was four commits on **one day**, 2026-07-20) runs ~2× faster than these numbers.
Both figures are given; plan against the range.

---

### Phase 0 — Measure what ships today. **~1 day. Gated on nothing. Do this first.**

Pure measurement. No shipped behaviour changes.

**Files touched:** `src/raman/analysis/calibration/{__init__,generators,harness}.py` (new),
`src/raman/analysis/calibration/records.json` (new, initial contents), `RESEARCH_NOTEBOOK.md`.
No existing module is modified.

**Tasks:**
- 0.1 Generators + harness + `CalibrationMeasurement` (with `seed` and `max_attainment_fraction`).
- 0.2 Measure the achieved error rate of the **four unmeasured** shipped tests: `sign_flip_mean`,
  `spearman_rho`, `tost_ci`, `paired_tost_ci`. Skip `welch_t` — already measured
  (`test_group_stats.py:126` plus the notebook's full-size run), and record that fact rather than
  re-spending 37 minutes on it (Reviewer B, §6.3).
- 0.3 Measure `max_attainment_fraction` for every one of them, on real-shaped data. This is what turns
  §1C's warning from a category into a measurement, and it is what answers the `spearman_rho`-under-ties
  question the plan would otherwise leave open.
- 0.4 **Measure the shared-row-intersection cost on the real well** (Reviewer A, I3): how many rows the
  intersection of the preprocessed and raw finite masks actually removes, and which ids. This is a change
  to a reported sample size on a shipped result; it belongs in the measurement-only phase, **not** as a
  Phase-1 side effect discovered afterwards. Its output fills the blank in mutation M1.
- 0.5 **Measure the paired arm's raw-availability.** `art["point_spectra_raw"]` exists and is
  round-filter-aware (`analysis_ingest.py:393`, `round_filter.py:133`). Record whether the current session
  actually carries it, because that determines whether a raw co-primary arm for nuclear-vs-cytoplasm is
  *constructible* at all (see Phase 6).

**Done means:** a committed `records.json` with four new measurements (each carrying its seed, its
`runtime_s`, and its `max_attainment_fraction`), plus a notebook entry giving claimed-vs-achieved α for
every shipped test and the measured intersection cost.

**Verified by:** the harness is deterministic given its seed — re-running one record twice must produce a
byte-identical `CalibrationMeasurement` except `measured_at`/`runtime_s`. Assert that as
`test_calibration_measurement_is_reproducible_given_its_seed`.

**Revert:** delete the directory. Nothing depends on it yet.

**Why first:** it is the cheapest phase, it is pure measurement, and **it sizes Phase S**. If
`sign_flip_mean` and the TOST bootstrap come back near-nominal, Phase S shrinks to registering them with
the evidence attached; if they come back at 0.10+, they are the highest-priority science fix in the repo.
This plan does not pretend to know which.

---

### Phase S — Fix the shipped science. **~0.5–1 day. Gated on Phase 0 only.**

This is v1's Phase 3.3, pulled forward. `paired_permutation_test` is a **shipped scientific path** (the
nuclear-vs-cytoplasm result the operator has already produced) whose statistic is structurally unable to
see the quiet fingerprint region. Studentizing a sign-flip statistic requires **none** of
`PreparationPolicy`, `TestSpec`, or the registry. Holding it behind two phases of plumbing is a week of
continued exposure for zero engineering benefit.

**Files touched:** `src/raman/analysis/group_stats.py`, `src/raman/analysis/test_group_stats.py`,
`src/raman/analysis/calibration/records.json`, `RESEARCH_NOTEBOOK.md`. Possibly `ask_panel.py` only if a
caption changes.

**Tasks:**
- S.1 Add `statistic: str = "studentized"` to `paired_permutation_test` (`:616`), computing
  `mean / (sd / √n)` per wavenumber with **both recomputed on every sign draw** (a null draw of the
  *same* statistic, not the mean rescaled by the observed SD). Retain `statistic="mean"` so the
  before/after comparison for the notebook is producible from one function.
  **Default is `"studentized"`.** Reasoning: the operator's standing instruction in the notebook is that
  pre-2026-07-21 numbers should be regenerated; shipping the fix defaulted-off would leave the pathology
  live behind a flag nobody sets.
- S.2 Guard the zero-SD case exactly as the two-group path does — `permutation_test` floors the standard
  error with a label-blind pooled typical SE (`group_stats.py:288` and the `floor2`/`degenerate` arguments
  to `_welch_t` at `:216`). Reuse that mechanism; do not invent a second one.
- S.3 Calibration record for `studentized_sign_flip|sign_flip|maxstat_fwer|two_sided`, plus the
  `max_attainment_fraction` for both statistics so the improvement is *measured*.
- S.4 If Phase 0 shows the TOST arms anti-conservative, replace the percentile bootstrap
  (`_percentile_ci`, `:184`) with **BCa**; if it shows them fine, register them with the evidence and stop.
  **This branch is decided by Phase 0's number, not by judgement.** Threshold: act if the achieved
  equivalence-declaration rate's Clopper–Pearson *lower* bound exceeds the nominal α.

**Done means:** the paired test defaults to a pivotal statistic; a calibration record exists for it; the
notebook records the old and new significant-wavenumber counts for the operator's nuc/cyt result **and
states plainly that the previously reported result should be regenerated**.

**Verified by:** `test_paired_permutation_null_is_quiet` (`:454`) still passes; a new
calibration-tier test at the real paired n; mutation M16.

**Revert:** flip the default back to `"mean"`. One line.

**Judgement call recorded (§5, D-3):** this changes a scientific result while the operator is away. It is
landed because (a) the current statistic's power failure is *measured*, not suspected, (b) the change is
one parameter default and is trivially revertible, and (c) the notebook entry makes the change and both
numbers visible before any figure is regenerated.

---

### Phase 1 — The prepared-data contract. **~2–3 days. Gated on nothing (can run parallel to S).**

**Files touched:** `src/raman/analysis/prepared.py` (new), `test_prepared.py` (new),
`src/raman/analysis/coprimary.py` (→ shim), `src/raman/analysis/group_stats_panel.py`,
`src/raman/analysis/ask_panel.py`, `src/raman/analysis/test_ask_panel.py`, `RESEARCH_NOTEBOOK.md`.

**Tasks:**
- 1.1 `prepared.py`: `PreparationPolicy`, `PreparedData`, `policy_from_recipe(recipe, arm)` (which reads
  `BuildRecipe.preprocess_config` verbatim), `prepare`. (~1 d)
- 1.2 `prepare_arms` with the shared finite-row mask over the primary arms, `n_intersect`, `dropped_ids`,
  and the sensitivity-arm rule from §1A behaviour-change 4. (~0.5 d)
- 1.3 `coprimary.raw_coprimary_matrix` → `DeprecationWarning` shim delegating to `prepare`. (~0.5 d)
- 1.4 **Panels call `prepare_arms`.** (~0.5 d) Sub-tasks, because this is where the panel work actually is:
  - **1.4a — where the dataset comes from.** `RamanDataset.from_art(_explore_source.get_art())`.
    This route **already exists and is the established idiom** — `ask_panel.py:158` and
    `heatmap_panel.py:123` both use it, and `_explore_ops["get_art"]` (`explore_window.py:2447`) publishes
    the round-filtered art with `spectra_raw`/`point_spectra_raw`/`wn_raw` copied on at `:1592-1594`.
    **No `ResultsWindow` ctx-contract change is required** for these two panels — see §6, R-3, where
    Reviewer B's B2 is partially rejected with this evidence.
  - **1.4b — thread discipline, and it is not optional.** `group_stats_panel._run` (`:356`) snapshots every
    shared-state and widget input on the **main** thread (`:383-391`) before scheduling `_compute` (`:393`)
    on a worker via `qt_worker.run_task`. **Build the `RamanDataset` in the snapshot block** (it is a cheap
    view over the art) and pass it into `_compute`; call `prepare_arms` inside `_compute`. Never call
    `get_art()` from the worker. `ask_panel`'s four `_ask_run_*` methods have the same structure
    (`:180`, `:386`, `:560`, `:663`, `:762`).
  - **1.4c — graceful absence.** `prepare_arms` omits an arm whose source is unavailable
    (`dataset.X_raw is None`). Panels must treat a missing `"raw"` key exactly as today's
    `if _ctx_is_not_none and br is not None` guard does (`group_stats_panel.py:406`). **A missing arm must
    never raise inside the worker** — that blanks the panel, which is the failure mode the project's
    boot-after-construction rule exists for.
  - **1.4d — test doubles.** The existing doubles supply an empty art:
    `test_ask_panel.py:69` passes `get_art=lambda: {}`; `test_analysis_panel.py:44` `_Ctx` and
    `test_band_assignments_panel.py:28` `_Ctx` have **no** `get_art` at all. So the primary regression risk
    is a stub with no raw data, and 1.4c is exactly its guard. Add
    `test_panels_run_with_no_raw_arm_available` driving the real builder against the existing empty-art
    double and asserting the preprocessed result still renders.
  - **1.4e — the legacy `ctx is None` path.** `group_stats_panel.py:402-406` deliberately skips the raw arm
    on the legacy Analysis tab, because those ids come from a *different segmentation source* and mapping
    them onto `band_results` could mispair cells. **Preserve that skip exactly**; `prepare_arms` on that
    path is called with `("preprocessed",)` only.
  - **1.4f — three `st["background_spectrum"]` reads deleted** (`group_stats_panel.py:385`,
    `ask_panel.py:252`, `ask_panel.py:432`). **The fourth (`band_assignments_panel.py:304`) survives Phase 1**
    and is removed in Phase 4.4. State the residual dependency in the commit message so nobody reads the
    field as dead.
- 1.5 **Gates G-A and G-B.** (~0.5 d)

**Done means:** one function produces every analysis matrix; the co-primary arms are on identical rows by
construction; `spike_threshold` drift is structurally impossible; `raw_coprimary_matrix` has exactly one
remaining caller (`band_assignments_panel.py:309`) and warns.

**Test strategy:** `test_prepared.py` with the M1–M6 mutations; `test_coprimary.py`'s 19 tests unchanged
as the equivalence gate; the new panel test from 1.4d.

**Verified by:** full fast suite (baseline 2350, expect ≈ +25); G-A; G-B; **`gui_capture --scenario
coverage`**; and — because this is a quantitative cross-module change — the fan-out adversarial-review
workflow, re-run after any fix it produces.

**Revert:** 1.1–1.3 revert cleanly (the shim keeps callers working). **1.3 and 1.4 must be ONE commit**
(Reviewer A): `prepare_arms` landing while the panels only partially migrate gives you two matrices again,
now under a *claim* of unity. That is the worst half-landed state in the plan. Keep the
`DeprecationWarning` on the shim so a stray caller is loud.

**Notebook entry (scientific):** arms now on identical rows, with the measured intersection cost from
Phase 0.4 and the §1A-2 methodological argument; raw arm sourced from the choke-point; the float32 result.

---

### Phase 2 — `TestSpec` + registry + engine + storage. **~1.5–2 days. Gated on Phase 1.**

**Files touched:** `src/raman/analysis/{test_spec,stat_registry,stats_engine,legacy_eras}.py` (new) and
their tests, `src/raman/core/app_state.py`, `src/raman/targeting/targeting_session.py`,
`src/raman/analysis/group_stats_panel.py`, `src/raman/analysis/ask_panel.py`,
`docs/superpowers/specs/2026-07-21-stats-semantics-eras.md` (new), `pyproject.toml` (markers only).

**Tasks:**
- 2.1 `test_spec.py`: `TestSpec`, `TestResult`, `signature()`, and `test_test_spec_purity.py` (the symtable
  guard, **with** the genexpr/lambda recursion from `test_build_recipe_purity.py:34-46`). (~0.5 d)
- 2.2 `stat_registry.py` with `Statistic`, `Correction`, `Diagnostic`, and `check_compatible` returning
  diagnostics. **`check_or_raise` raises only on `"refuse"`.** The `refuse` set is exactly the four rows in
  §1C; everything else is `warn`/`note`. (~0.5 d)
- 2.3 `stats_engine.run(spec, arms) -> TestResult`, **beginning with the `dataset_tokens == arms`
  assertion** (§1B). Panels build a spec and call it. (~0.5 d)
- 2.4 `stats_results` storage key + the read-only-legacy rule + `legacy_eras.era_for_commit` + the era
  table doc + the banner. (~0.25 d)
- 2.5 **F1, done correctly, lands here** — it needs nothing from the plate layer and it closes a live UI
  foot-gun today (both reviewers said to pull it forward):
  - `raw_p_floor_above_alpha` refusal (`correction == "raw"` only);
  - `monte_carlo_threshold_variance` warning (`n_perm < 10/alpha`);
  - `min_attainable_p(n_a_units, n_b_units, tail)` shipped as a function, wired to the
    `alpha_below_attainable_floor` refusal at the **cell** unit now (the well/round unit arrives in Phase 5).
- 2.6 `pyproject.toml`: register the `calibration` marker **only**. No `addopts`.

**Done means:** every panel run produces a `TestSpec` + `TestResult`; the result carries its diagnostics
non-dismissibly; results persist under `stats_results`; legacy payloads render an era banner.

**Test strategy:** M7, M8, M9, M13, M14, M15. `test_legacy_eras.py` and the `stats_results` round-trip
test **must use the real `core.app_state.AppState`** (§2D).

**Verified by:** full fast suite (expect ≈ +40); **`gui_capture --scenario coverage`**; one deliberate
save-session golden re-bless commit; `test_codebase_metrics` (the `napari_explorer.py` hazard).

**Revert:** safe by design — `check_compatible`'s non-`refuse` diagnostics are advisory, and the legacy
keys still round-trip. Revert order 2.5 → 2.4 → 2.3 → 2.2 → 2.1.

**Notebook entry:** infrastructure only, except the F1 refusals, which are a scientific guard and need a
short note.

---

### Phase 3 — Calibration as a standing category. **~1 day + ~3.7 h compute. Gated on Phase 2.**

**Files touched:** `src/raman/analysis/calibration/{test_calibration,test_records}.py` (new),
`records.json`, CI config.

**Tasks:**
- 3.1 `test_calibration.py` CI-sized sentinels (`@pytest.mark.calibration`, `n_rep=200`, synthetic,
  ≤ 60 s total) for every registry entry. (~0.5 d)
- 3.2 `test_records.py`: completeness + the **per-callable, docstring-stripped** AST staleness pin
  (§1D). Includes M12's guard: a docstring-only edit must NOT invalidate a record. (~0.5 d)
- 3.3 **Gate G-C**: the full-size `records.json` run (`n_rep=500`, `n_perm=500`, `h0_from_real_shape`) for
  every registered combination, with the measured `runtime_s` written into the notebook to correct
  §1D's ~3.7 h estimate. (compute, not developer time)
- 3.4 Explicit CI job `pytest -m calibration src`.

**Done means:** achieved α is asserted for every shipped test; a new statistic cannot ship without a record;
editing a pinned callable's *code* (not its prose) fails CI until re-measured.

**Verified by:** M10, M11, M12, each executed and its RED message recorded.

**Revert:** additive; a half-landed Phase 3 is safe.

**Notebook entry (scientific):** the full-size table, and the corrected compute budget.

---

### Phase 4 — ONE question→test mapping, and the last `coprimary` caller. **~1.5 days. Gated on Phase 2.**

**Files touched:** `src/raman/analysis/question_map.py` (new) + tests,
`src/raman/analysis/group_stats_panel.py`, `src/raman/analysis/ask_panel.py`,
`src/raman/analysis/band_assignments_panel.py`, `src/raman/analysis/test_band_assignments_panel.py`,
`src/raman/app/napari_explorer.py` (**delegator line `:723`-adjacent only — NOT inside `main()`**),
`src/raman/analysis/coprimary.py` (deleted), `src/raman/analysis/test_coprimary.py` (migrated).

**Tasks:**
- 4.1 `question_map.py`: `QuestionType`, `QUESTION_TYPES`, `spec_for`. No `interpretation` field, no
  `unit_rule` field. (~0.5 d)
- 4.2 **Migrate the FIRST panel to `spec_for` and land the cross-panel guard IN THE SAME COMMIT.**
  Reviewer A's sequencing point 4, and it is right: a half-landed Phase 4 with one panel on `spec_for` is
  otherwise invisible. The guard is `test_no_panel_constructs_a_TestSpec_directly` (static, so it passes
  trivially before either migration and stays meaningful after) plus
  `test_group_stats_and_ask_produce_identical_specs_for_the_same_question` (which necessarily lands with
  the second panel — so land the second panel in the *next* commit, not later). (~0.25 d)
- 4.3 Migrate the second panel. (~0.25 d)
- 4.4 **`band_assignments_panel` migration — Blocker 2's resolution.** (~0.4 d)
  `band_assignments_panel.py:309` calls `_cop.raw_coprimary_matrix(br, np.asarray(ids), wn, bg)` — a
  **fourth** caller v1 never mentioned, in a panel whose Raw arm would simply vanish if the module were
  deleted under it (Reviewer B, B1).
  The panel is constructed as
  `_BandAssignmentsPanel(ctx=None, *, _targeting_bridge=None, cfg=None, _label_css=None)` (`:85`) — it
  receives **no `_explore_source`**, so unlike the other two panels it genuinely cannot reach `get_art()`.
  **Decision: inject `_explore_source`.** Add it as a keyword-only parameter to
  `build_band_assignments_widget` (`:656`) and `_BandAssignmentsPanel.__init__` (`:85`), defaulting to
  `None`, pass it from the `napari_explorer` delegator, and read the dataset with
  `getattr(self, "_explore_source", None)`.
  Reasoning: it is the same one-keyword idiom every other analysis panel already uses
  (`group_stats_panel.py:157`, `napari_explorer.py:719,723`), it is ~4 lines, it makes the module deletion
  honest, and a `getattr`-guarded optional keyword cannot break the panel build.
  **When `_explore_source` is absent (the test doubles), the Raw arm degrades to its existing
  "Raw co-primary arm unavailable" message (`:312-313`) — no new failure mode.**
  **Scientific note required:** this panel's Raw arm changes from a `br.spectra` (float64, unfiltered)
  reconstruction to `X_raw` (float32, round-filter-aware). It is a *displayed mean ± SD spectrum*, not an
  inference, but it is a visible number change and needs one notebook line.
- 4.5 Delete `coprimary.py`; migrate its real-fixture tests into `test_prepared.py` verbatim. (~0.1 d)

**Done means:** no panel constructs a `TestSpec`; both panels produce identical signatures for the same
question; `coprimary.py` is gone; the fourth `background_spectrum` reader is gone.

**Verified by:** the two guards; full fast suite; **`gui_capture --scenario coverage`** (three panels
rewired — this is the highest-risk boot phase in the plan).

**Revert:** 4.5 → 4.4 → 4.3 → 4.2 → 4.1, each a separate commit.

**Explicitly NOT in Phase 4:** "both panels render controls from the map". Dropped — §6, R-4.

---

### Phase 5 — Unit doctrine and the attainable-α refusal. **~1 day. Gated on Phase 2.**

Pooling is **cut** from this plan (§6, R-2). What remains needs nothing from the plate layer.

**Files touched:** `src/raman/analysis/unit_for.py` (new) + tests, `stat_registry.py`,
`group_stats_panel.py` / `ask_panel.py` (caption only).

**Tasks:**
- 5.1 `unit_for(scope) -> (unit, reason)`: the coarsest grouping present (well ⊃ round ⊃ batch), per the
  accepted resolution (`docs/superpowers/planning-gaps-and-decisions.md:74`, Gap #20). One function, one
  doctrine; the ML side will consume the same function as its CV grouping unit. (~0.4 d)
- 5.2 Wire `min_attainable_p` (shipped in 2.5) to the resolved unit, so the
  `alpha_below_attainable_floor` refusal fires at the **well/round** level too:
  *"with 3 vs 3 wells there are 20 distinct relabelings, so the smallest attainable two-sided p is 0.10;
  this design cannot reject at α = 0.05 regardless of how many permutations you run. Options: add wells,
  or analyse at the cell level and label the result descriptive-only."* (~0.2 d)
- 5.3 **The replication caption, worded against the existing primitive** (Reviewer A, I5).
  `batch_grouping.n_batches` (`batch_grouping.py:44`) **discards `LEGACY_BATCH`** (`:53`, `:19`), so the
  operator's current legacy well reports **0**, not 1. The condition is therefore `n_batches <= 1` and the
  text must cover both: *"0 identified acquisition batches (undated session)"* and *"a single batch"*.
  It rides in `TestResult.diagnostics`, which is a field of the saved result, so it travels into the export
  by construction — which is exactly what a dismissible toast cannot do
  (`docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md`, recommendation 13). (~0.4 d)

**Done means:** every result declares its exchangeable unit and why; an unattainable α is refused with an
explanation; a single-batch result carries a persistent, exported caption.

**Verified by:** M15; **`gui_capture --scenario coverage`** (captions change).

**Notebook entry (scientific):** permutation unit doctrine and the attainable-α refusal.

---

### Phase 6 — `PreparedPoints`: bringing the paired arm into the contract. **~1–1.5 days. Deferred; gated on Phase 1.**

**This is Blocker 1's resolution, and the decision is: the paired nuclear-vs-cytoplasm path is explicitly
OUT of Phase 1.**

**The problem, verified.** The nuc/cyt path (`ask_panel.py:560-605` and `:663-699`) is built from
per-**point** preprocessed spectra (`_explore_source.get_point_spectra()`, `:584`) plus `mosaic_cells`
(`:590`), the nucleus mask (`:579`), `reconstruct_point_positions` (`imaging/nucleus_points.py:14`),
`label_points` (`:40`) and `paired_cell_deltas` (`:52`, which forms `mean(nuc) − mean(cyt)` from
already-preprocessed points). `PreparedData` is `X: (n_rows, n_wn)` with `ids` per **cell** and a
`row_meta` with no sub-point or region axis. It cannot represent this.

**Decision and reasoning:**
1. **Phase 1 scopes it out, explicitly.** `question_map`'s `paired_region_difference` /
   `paired_region_equivalence` get `default_arms = ("preprocessed",)` and keep calling
   `paired_cell_deltas` → `paired_permutation_test` directly. `prepare_arms` is not on that path in
   Phases 1–5. This is stated in the code as a comment citing this section, not left to be discovered.
2. **The science fix does not wait for it.** Phase S studentizes the paired test with no contract change
   at all. This is the whole reason the sequencing was inverted: v1 called the paired test its "first real
   deliverable" *and* buried the fix at day ~7–9 behind plumbing the fix does not need.
3. **A raw co-primary arm for this path is *constructible* but is a separate scientific decision.**
   Reviewer A wrote that the path has "no raw co-primary arm at all". That is true of the *code*, but
   `art["point_spectra_raw"]` exists, is stored at `analysis_ingest.py:393`, and is round-filter-aware
   (`round_filter.py:133`). So the *data* is there. Building the arm would change what the nuc/cyt test
   reports and requires deciding the `aggregation` operator for it (REG #1 territory — the paired path is
   the `mean(preprocess)` side of that very inconsistency). **Do not build it silently as a side effect of
   a plumbing phase.** Phase 0.5 records whether the data is present so the decision can be made on facts.
4. **Phase 6 adds `PreparedPoints` when it is worth it**, budgeted at ~1–1.5 days:
   ```python
   @dataclass(frozen=True)
   class PreparedPoints:
       X: np.ndarray        # (n_points, n_wn) float64
       cell_id: np.ndarray  # (n_points,) int64 — the pairing key
       region: np.ndarray   # (n_points,) — "nucleus" | "cytoplasm" | "" (unlabelled)
       wn: np.ndarray
       policy: PreparationPolicy   # SAME dataclass; aggregation="mean_of_preprocess"
       ...
       def collapse(self, by="region") -> PreparedData:
           """The paired-delta reduction, made explicit and declared."""
   ```
   With that, `paired_cell_deltas` becomes `PreparedPoints.collapse()` and the paired path joins the
   contract without special-casing it.

**Done means:** the paired path is either explicitly out (Phases 1–5) or fully in (Phase 6) — never
half-in under a claim of unity.

---

### Explicitly deferred / out of scope

- **Pooled cross-well preparation (`prepare_pooled`).** Cut — §6, R-2. The *contract* it must satisfy is
  recorded there so the plate work has a target.
- **Deciding REG #1** (`preprocess(mean)` vs `mean(preprocess)`,
  `docs/superpowers/planning-gaps-and-decisions.md:107`). This plan makes it *expressible and recordable*;
  the pre-registered A/B remains operator-gated. Landing the engine first means the A/B runs as two
  policies under one spec instead of a bespoke script.
- Replacing max-stat FWER / permutation-FDR with any other multiplicity method. They are the right
  dependence-agnostic choices under L2 and are not in question.
- Bayesian or mixed-effects alternatives to permutation inference.
- The zarr backend. `PreparedData` is backend-agnostic by construction.
- Multi-batch acquisition (Decision #3, operator-owned).

**Critical path:** `0 → S → 1 → 2 → {3, 4} → 5`. Phases 3 and 4 are independent of each other; Phase 6 is
optional and can be picked up any time after Phase 1.
**Total for 0–5: ~7.5–9.5 developer-days plus ~4 h of unattended compute**, or roughly half that at the
repo's demonstrated pace on comparable work.

---

## Part 5 — Judgement calls made in this revision

Where the reviewers left something open, this document decides it. The implementer should not have to ask.

| # | Question left open | Decision | Reasoning |
|---|---|---|---|
| D-1 | Scope the paired nuc/cyt arm out of Phase 1, or add `PreparedPoints`? | **Out of Phase 1**, `PreparedPoints` deferred to Phase 6 (~1–1.5 d, budgeted). | The science fix (Phase S) needs no contract change; building a point-level contract to host a fix that does not need it inverts the priority. Phase 6 exists so "out of scope" does not become "never". |
| D-2 | How does `band_assignments_panel` survive `coprimary.py`'s deletion? | **Inject `_explore_source`** (keyword-only, `getattr`-guarded), migrate in Phase 4.4, delete the module in 4.5. | Same idiom as every other analysis panel; ~4 lines; a `getattr`-guarded optional keyword cannot break the build; and the alternative (keeping the module alive for one caller) preserves the second source of truth this plan exists to remove. |
| D-3 | Land Phase S while the operator is away? | **Yes**, defaulted on, with `statistic="mean"` retained for the comparison. | The power failure is measured (Phase 0), not suspected; the change is one default and is trivially revertible; the notebook records both numbers before any figure is regenerated. |
| D-4 | The sensitivity arm's finite-row rule. | Shared mask from the **primary arms only**; sensitivity subset to those rows; per-variant `n_dropped` **reported**, never silently dropped. | A robustness check on a different sample is the defect being fixed one layer up. Cheap: `permutation_test` already reports `n_a`/`n_b`. |
| D-5 | What happens if G-B (float32 raw arm) fails? | **Widen on read at the `X_raw` prepare boundary; do not stop Phase 1.** Keep `_STORE_DTYPE` float32. | Cost is 8.4 MB for one well and known in advance. "Stop the phase" over-dramatises a fallback with a known price. Methods note required either way, because the source change alters published numbers regardless. |
| D-6 | TOST fix: BCa or not? | **Decided by Phase 0's number**, threshold stated: act iff the achieved equivalence-declaration rate's Clopper–Pearson *lower* bound exceeds nominal α. | Removes the judgement call from the implementer entirely. |
| D-7 | `records.json` size. | `n_rep = 500`, `n_perm = 500`. | CP half-width ~0.02 at α=0.05 — ample to separate 0.05 from 0.09, which is the decision being made. Takes the gate from ~24 h to ~3.7 h. |
| D-8 | MLflow relationship (Reviewer B, I9). | **Stats results stay in the session bundle. Do NOT log `TestResult` to MLflow.** The shared artefact is `PreparedData.token()`, which the ML side logs to MLflow as a *param*. | (a) A stats result is bound to one well's session and must survive reopening that session on another machine — the session zip is the archival unit here. (b) MLflow's local file store is a separate directory not covered by the session save/restore chain, so a result logged only there is unreproducible from the artefact. (c) One shared *identifier* across two stores gives cross-system identity without two provenance systems. Recorded here so `2026-07-15-experiment-plate-ml-program-plan.md` Task 0.9 can consume it. |
| D-9 | pydantic v2 for the spec dataclasses? | **No.** Frozen dataclasses with canonical-JSON `signature()`. | `BuildRecipe` proves the idiom in this repo, including the symtable purity guard. Consistency with a working local idiom beats a new dependency. (Both the reviewer who raised it and this plan agree.) |
| D-10 | One version stamp or three? | **One.** `STATS_ENGINE_VERSION` lives in `prepared.py`; `test_spec.py` imports it. | Three stamps drift and none of them is the one you check. |

---

## Part 6 — Reviewer recommendations NOT applied, with evidence

Both reviews were high quality; these are the exceptions, and each is backed by a check against
`9bd0747`.

**R-1 — `run_spec.py` / the `RunSpec` base: DROPPED (agreeing with Reviewer B, over v1).**
Not a rejection — recording it so a reader of v1 knows it was deliberate. There is exactly one consumer;
extracting a base class from one instance is guessing, and the ML side has already committed to MLflow for
its half (D-8). The genuinely shared piece is `unit_for(scope)`, shipped standalone in Phase 5.1.

**R-2 — `prepare_pooled` and the whole pooled-preparation section: CUT (agreeing with Reviewer B's B3).**
Verified: `WellHandle` (`src/raman/session/experiment.py:22`) is deliberately lightweight — the module
docstring says *"never bf_img/labels/FL arrays"* (`:3`) — and the only handle→art path is `swap_active`
(`:102`), which drives the **single shared** `AppState` through a Qt `driver` protocol (`driver.load` at
`:154`). There is no `art_for(handle)`. A headless per-well build path does not exist and is not a
stats-layer deliverable. **The contract it must eventually satisfy is recorded here so the plate work has
a target:** identical policy token across wells or refuse; axis compatibility resolved by
resample-onto-canonical-grid with the max residual recorded in the policy and a refuse-above-threshold
rule; background stays per-well and the policy records `background="measured_blank@per-well"`; round scope
declared per well. The residual threshold must come from the existing multi-round well (measurement, not
invention) and cannot be derived from code — that is a real open item (§7).

**R-3 — "The panels cannot reach `X_raw`" (Reviewer B, B2): PARTIALLY REJECTED.**
The premise is that `ResultsWindow` builds `ctx` as a `types.SimpleNamespace` projection
(`src/raman/analysis/results_window.py:175-210`) omitting `spectra_raw`/`wn_raw`/the art, so Phase 1.4
"silently requires a ctx-contract change plus updates to three `_Ctx` test doubles".
**The ctx observation is correct** — `:175-210` exposes `get_data`, `wavenumbers`, `selected`,
`group_a/b`, `gate_group`, `area`, `fl`, `fl_cid`, `ids`, `app_state`, and no raw keys.
**The conclusion does not follow, because `ctx` is not the route.** Verified:
- `_explore_ops["get_art"] = lambda: art` (`src/raman/app/explore_window.py:2447`) publishes the live art;
- that art is the **round-filtered** one, and `spectra_raw` / `point_spectra_raw` / `wn_raw` are copied onto
  it in place at `explore_window.py:1592-1594` (sourced from the filtered `out`, per the comment at
  `:1584-1591`);
- `RamanDataset.from_art` maps those keys onto `X_raw`/`wn_raw` (`session/raman_dataset.py:76,134-136`);
- **and two panels already do exactly this**: `ask_panel.py:158` and `heatmap_panel.py:123` both call
  `RamanDataset.from_art(_explore_source.get_art())`.
So **no ctx-contract change is needed** for `group_stats_panel` or `ask_panel`; Phase 1.4a uses the
established idiom. What survives from the blocker, and is kept as explicit sub-tasks: the test doubles
supply an empty art (`test_ask_panel.py:69` → `get_art=lambda: {}`; the `_Ctx` classes at
`test_analysis_panel.py:44` and `test_band_assignments_panel.py:28` have no `get_art` at all), so graceful
absence is mandatory (1.4c/1.4d); the worker-thread failure mode is real (1.4b); and
**`band_assignments_panel` genuinely has no `_explore_source`** (`:85`) — which is a real gap, and is
resolved as D-2 rather than as a ctx change.

**R-4 — Phase 4.2 "both panels render controls from the map": DROPPED (both reviewers, independently).**
F2 is a *presentation* divergence; the *computation* divergence closes the moment both panels go through
`spec_for` + `engine.run`. Declarative control rendering is the expensive half and it puts widget
construction behind a data table — the highest-risk edit category in this codebase per the project's own
boot-after-construction rule. It would fight `_AskPanel`'s capture-binding preamble and a
`build_group_stats_widget` that is now **479** lines (measured on `9bd0747`; it was 444 when v1 was
written, and grew because the explainer landed). Kept: `spec_for` as the single constructor, the static
"no direct `TestSpec(`" guard, and the cross-panel signature-equality test — those give the anti-drift
property at a fraction of the risk.

**R-5 — Registering `mean_diff` purely to refuse it: NOT DONE (agreeing with Reviewer A's D3, for a
stronger reason).** Reviewer A argued the regression is already structurally impossible.
Verified: `permutation_test` has no statistic parameter (`group_stats.py:230`), and
`test_group_stats.py:157` asserts `fwer_mean > 2.0 * alpha`, so it goes RED on any revert. **The stronger
reason: there is no production implementation to point at.** A `Statistic` entry needs `compute` and
`permute` callables; the superseded statistic exists only as a *test helper*
(`_fwer_reject_mean_diff`, used by `test_group_stats.py:152`), so registering `mean_diff` would mean
promoting a test fixture into production code purely in order to reject it. The executable explanation
lives in the era table instead (§2B).

**R-6 — "`MAX_SUBSCRIPTS` is the one Phase 1 could reduce — worth claiming as a deliverable"
(Reviewer A, C2): REJECTED on measurement.** The `MAX_FN_LINES` half of C2 is correct and is adopted (§3D).
The `MAX_SUBSCRIPTS` half is not. Measured on `9bd0747` with the gate's own regexes
(`test_codebase_metrics.py:285-292`, `\b_state\[` + `\bart\[` over non-test src modules): **total 424**
against a ceiling of 427. Per-file, the analysis modules this plan touches contribute almost nothing —
`ask_panel.py` **4**, `results_window.py` **7**, `perplexity_animation_panel.py` **1**,
`results_snapshot.py` **2**, and `group_stats_panel.py` / `band_assignments_panel.py` **0** each. The mass
is elsewhere: `targeting_session.py` 97, `targeting_acquisition.py` 70, `targeting_display.py` 62,
`targeting_segmentation.py` 54, `targeting_registration.py` 40, `targeting_gating.py` 26, `app_state.py`
18, `explore_window.py` 14, `targeting_window.py` 12 — 393 of the 424 in targeting-layer modules this plan
does not touch. **This work cannot meaningfully move that ceiling and must not claim it.** What is true and
is kept: three of headroom is thin, so any incidental new `art[` in a touched file is a CI hazard — prefer
`RamanDataset` field access, which this plan pushes toward anyway.

**R-7 — "the era machinery is a fully-specified migration for a population already condemned"
(Reviewer A, D4): PARTIALLY APPLIED.** The `legacy_spec_from_payload` reconstruction, the `UNKNOWN`
sentinel and `stats_results_view` are **cut** — a spec that is mostly `UNKNOWN` has no consumer, and
building one is how a fabricated provenance record gets born. The era table + `era_for_commit` + the banner
are **kept**, because they cost ~20 lines and they turn a paragraph the operator must remember into
something the UI says. v1's mutations M7/M8 are re-expressed as M9 against `era_for_commit`.

---

## Part 7 — What still needs a human

Stated plainly rather than papered over. Everything else in this document is decided.

1. **Whether Phase S may land while the operator is away.** D-3 decides to land it, with reasoning. It
   changes the statistic behind a scientific result the operator has already produced. If the operator
   would rather see Phase 0's numbers first, Phase S is one commit and can be held — but nothing else in
   the plan blocks on it.
2. **REG #1 — `preprocess(mean)` vs `mean(preprocess)`.** Operator-owned
   (`docs/superpowers/planning-gaps-and-decisions.md:107`). This plan makes it recordable; it does not
   decide it.
3. **The canonical-grid resample residual threshold** for pooled analysis. Must be measured on the
   existing multi-round well; not derivable from code. Blocks the cut pooling work (R-2), nothing here.
4. **When to spend the ~3.7 h of full-size calibration compute** (Phase 3.3 / gate G-C), and on which
   machine. The CI-sized tier does not need it; the committed evidence does.
5. **Whether the band-assignments Raw arm should switch to `X_raw`** (Phase 4.4). It changes a *displayed*
   mean ± SD spectrum. D-2 decides to do it (consistency beats a preserved discrepancy), but it is a
   visible change and the operator may want the before/after.
6. **The 1908-vs-1914 group-size discrepancy** the notebook itself flags (`RESEARCH_NOTEBOOK.md:872-882`)
   with the recommendation to *persist the named group map in the session bundle alongside the gate*. This
   plan uses 1908 (the pinned number) and does not resolve it. It is a real data-provenance gap and it
   would be a natural companion to `stats_results`.

---

## Appendix — File manifest

**New:**
```
src/raman/analysis/prepared.py                 PreparationPolicy, PreparedData, prepare, prepare_arms,
                                               policy_from_recipe, STATS_ENGINE_VERSION
src/raman/analysis/test_spec.py                TestSpec, TestResult
src/raman/analysis/stat_registry.py            Statistic, Correction, Diagnostic, check_compatible,
                                               check_or_raise, REGISTRY, min_attainable_p
src/raman/analysis/stats_engine.py             run(spec, arms) -> TestResult
src/raman/analysis/question_map.py             QuestionType, QUESTION_TYPES, spec_for
src/raman/analysis/legacy_eras.py              era_for_commit, ERA_TABLE, banner_for_payload
src/raman/analysis/unit_for.py                 unit_for(scope) -> (unit, reason)          [Phase 5]
src/raman/analysis/calibration/{__init__,generators,harness}.py
src/raman/analysis/calibration/records.json
src/raman/analysis/test_prepared.py
src/raman/analysis/test_test_spec.py
src/raman/analysis/test_test_spec_purity.py    symtable guard; MUST copy test_build_recipe_purity.py:34-46
src/raman/analysis/test_stat_registry.py
src/raman/analysis/test_stats_engine.py
src/raman/analysis/test_question_map.py
src/raman/analysis/test_legacy_eras.py         MUST use the real core.app_state.AppState
src/raman/analysis/test_unit_for.py                                                        [Phase 5]
src/raman/analysis/calibration/test_calibration.py   @pytest.mark.calibration
src/raman/analysis/calibration/test_records.py       fast: completeness + per-callable staleness pin
docs/superpowers/specs/2026-07-21-stats-semantics-eras.md
```

**Modified:**
```
src/raman/analysis/coprimary.py            -> deprecation shim (Ph1), DELETED (Ph4.5)
src/raman/analysis/group_stats.py          statistic/permute callables extracted for the registry;
                                           paired_permutation_test gains `statistic=` (Phase S)
src/raman/analysis/correlation.py          same extraction
src/raman/analysis/group_stats_panel.py    _run/_compute -> prepare_arms + spec_for + engine.run
src/raman/analysis/ask_panel.py            all five _ask_run_* -> the same
src/raman/analysis/band_assignments_panel.py  + _explore_source injection; raw arm -> prepare  [Ph4.4]
src/raman/app/napari_explorer.py           delegator passes _explore_source to band assignments.
                                           *** DO NOT ADD A LINE INSIDE main() — it is at 796 == MAX_FN_LINES ***
src/raman/core/app_state.py                + stats_results in SAVABLE_KEYS + AnalysisState + to_dict/from_dict
src/raman/targeting/targeting_session.py   bundle/restore stats_results
src/raman/analysis/test_coprimary.py       real-fixture tests migrate to test_prepared.py  [Ph4.5]
src/raman/analysis/test_ask_panel.py       + no-raw-arm regression test
src/raman/analysis/test_band_assignments_panel.py   + _explore_source-absent regression test
pyproject.toml                             [tool.pytest.ini_options] markers = ["calibration: …"]  ONLY.
                                           *** NO addopts — it would change every `pytest <path>` run ***
RESEARCH_NOTEBOOK.md                       one entry per phase with scientific content (0, S, 1, 3, 4.4, 5)
```

**Notebook entries required** (per `CLAUDE.md`, newest first, committed with the code they describe):
Phase 0 — *scientific* (measured error rates of every shipped test; the intersection cost; the
`max_attainment_fraction` table). Phase S — *scientific* (the paired statistic changed; old and new counts;
"regenerate the nuc/cyt figure"). Phase 1 — *scientific* (arms on identical rows and why that makes the raw
arm's sample preprocessing-dependent; raw arm sourced from the choke-point; the float32 result).
Phase 2 — *infrastructure*, plus a short note on the F1 refusals. Phase 3 — *scientific* (the full-size
table; the corrected compute budget). Phase 4 — *infrastructure*, plus one line for the band-assignments
Raw-arm source change. Phase 5 — *scientific* (permutation unit; attainable-α refusal).

---

## Changes from v1

Auditable list of every substantive change, and why.

### Blockers resolved

| # | v1 | v2 | Why |
|---|---|---|---|
| B-1 | Called the paired nuc/cyt test the plan's "first real deliverable" while `PreparedData` could not represent it. | **Explicitly scoped OUT of Phases 1–5**; `PreparedPoints` added as Phase 6 (~1–1.5 d, budgeted). The science fix moved to Phase S, which needs no contract at all. | `PreparedData` is per-cell with no sub-point/region axis (`ask_panel.py:560-605`, `nucleus_points.py:52`). Half-including it would falsify "ONE prepared-data contract" on day one. |
| B-2 | Phase 4 said "module deleted"; `band_assignments_panel.py:309` was never mentioned. | Added as the **fourth** caller; Phase 4.4 injects `_explore_source` and migrates it; deletion moved to 4.5 *after* that. | Deleting the module as written would silently delete that tab's Raw arm. |
| B-3 | "Panels call `prepare_arms`" with no route costed. | **Partially rejected** (§6, R-3) with evidence that `_explore_source.get_art()` is the established route and already carries the raw keys. Kept as explicit sub-tasks: graceful absence (1.4c), test doubles (1.4d), worker-thread discipline (1.4b), legacy `ctx is None` skip (1.4e). | `explore_window.py:2447` + `:1592-1594`; `ask_panel.py:158`; `heatmap_panel.py:123`. No ctx-contract change is required. |
| B-4 | `prepare_pooled(handles)` budgeted in a 3–4 day Phase 5. | **Cut entirely**; the contract it must satisfy is recorded for the plate work. Phase 5 shrinks to `unit_for` + the attainable-α refusal + the replication caption (~1 d). | `WellHandle` is deliberately lightweight (`experiment.py:3,22`); the only handle→art path is Qt-driven `swap_active` (`:102,154`). Headless materialization does not exist. |
| B-5 | `check_compatible` hard-refused `sign_flip_mean` + `maxstat_fwer`, and tried to evaluate the Janssen condition from a spec-only lookup. | **Redesigned**: three severities (`refuse`/`warn`/`note`); exactly four refusals, all genuine impossibilities; native-scale-under-max-stat becomes a **power** warning gated on a *measured* `max_attainment_fraction`; the Janssen check takes `prepared` and reports the actual n and SD ratio. | Single-step max-T controls FWER under subset pivotality regardless of scale; the sign-flip null is exact. The refusal would have rejected a **valid** test. The Janssen condition is a property of the data. |
| B-6 | F1: "the UI lets the operator select a combination in which rejection is arithmetically impossible." | **Split three ways**: refusal for `correction == "raw"` when `1/(n_perm+1) > alpha`; refusal for exhaustive-null granularity when `alpha < 1/G` (mechanism spelled out); warning for Monte-Carlo threshold variance when `n_perm < 10/alpha`. | `_finalize:159-171` — the p-floor binds only `p_raw`, reachable only via `_gs_sig_mask`'s `raw` branch (`napari_explorer.py:313-314`). Under max-stat FWER the threshold is a sampled quantile: unstable, but rejection is possible. |
| B-7 | Module-level AST pin over three modules; `records.json` at n_rep ≥ 2000 (~24 h). | **Per-callable, docstring-stripped, `include_attributes=False`** pin over a named list (registry `compute`/`permute`, corrections' `apply`, `_finalize`, the CI helpers). `n_rep = 500`, `n_perm = 500` ⇒ **~37 min/combination, ~3.7 h total**, with `--only <spec_key>` so a single-statistic edit re-measures one record. Cost of editing `_finalize` stated honestly. | The cited precedent — guard G1 in `docs/superpowers/specs/2026-07-20-m4-swap-cost-measurement-and-rescope.md:120-123` — pins **named functions**; `ast` keeps docstrings as `Constant` nodes, so a module pin fires on prose edits. CP half-width at n_rep=500 is ~0.02 — ample for the 0.05-vs-0.09 decision. |

### Corrections folded in

- **`PreparationPolicy` no longer duplicates preprocessing config.** Fifteen fields → **eight**;
  `preprocess_config` is embedded verbatim from `BuildRecipe` (`build_recipe.py:108,155`), which reads
  `RamanPreprocessor.get_params()` (`preprocess.py:177-194`). v1's
  `assert policy == policy_from_preprocessor(...)` is gone with the duplication that required it.
  (Note: the accessor is `get_params()`, not `.params` as one review wrote.)
- **Four `background_spectrum` readers, not three** — `group_stats_panel.py:385`, `ask_panel.py:252`,
  `ask_panel.py:432`, `band_assignments_panel.py:304`. Phase 1 removes three; Phase 4.4 removes the fourth.
- **Ten `seed=0` statistical call sites, not five** — `group_stats_panel.py:396,421,427`;
  `ask_panel.py:256,271,436,452,612,715,827`. "Five" was the count of distinct test *functions*.
- **`AnalysisState.to_dict`/`from_dict` (`app_state.py:192,203`)**, not `to_persisted`/`from_persisted`,
  which do not exist. `SAVABLE_KEYS` is at `:27`.
- **A third persisted result exists** — `field_reconstruction_result` (`app_state.py:170,197,209`) — and is
  now **explicitly excluded** with a stated reason.
- **`measure_error_rate` / `CalibrationMeasurement` now carry a `seed`** (and a `max_attainment_fraction`,
  and `pinned_ast_hashes`).
- **`n_points_available` added to `PreparationPolicy`** so the token cannot claim a spike policy that could
  not be applied on a rehydrated session (`analysis_ingest.py:73-75`).
- **No global `addopts` in `pyproject.toml`** — the section holds only `testpaths = ["src"]` (`:105-109`),
  so `addopts` would silently change every `pytest <path> -q`. An explicit CI job instead.
- **`MAX_FN_LINES = 796` and `napari_explorer.main` measures exactly 796** — recorded as a standing CI
  hazard for Phases 2 and 4, with an explicit "do not add a line inside `main()`" in the manifest.
  The `MAX_SUBSCRIPTS` half of that recommendation is **rejected on measurement** (§6, R-6).
- **`599` vs `617`.** 599 belongs to the `pre-1.a` mean-difference era; today's raw count is **617**
  (`RESEARCH_NOTEBOOK.md:1101`). Both now appear in the right places.
- **`n_batches <= 1`, not "single batch"** — `batch_grouping.py:44,53` discards `LEGACY_BATCH`, so a legacy
  well reports **0**. The caption text covers both.
- **`PreparedData.X` float64 with a corrected memory figure** — ~28 MB for both arms of one well, replacing
  v1's 330 MB (a pooled 24-well number, in a section now cut).
- **Sensitivity-arm finite-row rule decided** (D-4) — it was undecided in v1.
- **Shared row-dropping reported honestly** — `n_by_arm` **and** `n_intersect` **and** named `dropped_ids`,
  plus the methodological note that intersecting makes the RAW arm's sample preprocessing-dependent.
- **TOST calibration accounts for the estimated margin** — plant at `margin × TRUE SD`, test against the
  app's estimated margin (`group_stats.py:459-462`), report bootstrap coverage and margin sampling
  variability separately.
- **`stats_engine.run` asserts `dataset_tokens` describes `arms`** (mutation M13).
- **No fabricated numbers in the mutation table** — v1's `2041 != 2044` is replaced by a blank filled from
  Phase 0.4's measurement.
- **`gui_capture --scenario coverage` runs at the end of every panel-touching phase** (1, 2, 4, 5), not
  just 2 and 4.

### Structural changes

- **Sequencing inverted**: `0 → S → 1 → 2 → {3,4} → 5 → 6`. The paired-test science fix (v1's Phase 3.3,
  at day ~7–9) is now Phase S, immediately after the measurement phase. Both reviewers reached this
  independently and v1 half-argued it without committing.
- **`RunSpec` base class cut** (R-1). **Pooled preparation cut** (R-2). **Declarative control rendering
  cut** (R-4). **`grid`/`grid_max_residual_cm1` removed from the Phase-1 policy.** **`mean_diff` not
  registered** (R-5). **`legacy_spec_from_payload` + `UNKNOWN` + `stats_results_view` cut**; the era table
  and banner kept (R-7). **Three version stamps → one** (D-10). **`QuestionType.interpretation` and
  `unit_rule` removed** (`ask_summary.py` owns interpretation; `unit_for` owns the unit rule).
- **G-B no longer stops Phase 1** (D-5); the fallback and its 8.4 MB price are decided in advance.
- **Every phase now states**: files touched, done-means, test strategy, verification (including a boot
  check where panels change), and a revert story. v1 stated only tasks and estimates.
- **Reviewer A's blocker B3 (the `feat/stats-explainer` collision) is resolved**, not deferred — the branch
  merged at `77d4ef0`. Its consequences (the 479-line builder, the exactly-at-ceiling `main()`, the new
  `stats_explainer.py` / `diff_display.py` / `docs/methods/…` files) are folded in.
- **All file:line citations re-anchored to `9bd0747`.** v1 was written against `912183c` and the reviewers
  found pervasive drift even before `feat/stats-explainer` landed on top of it.
