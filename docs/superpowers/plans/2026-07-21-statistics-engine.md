# Statistics engine — implementation plan

**Date:** 2026-07-21
**Status:** Plan. Direction approved by the operator. **No production code written for this document.**
**Scope owner:** `src/raman/analysis/` (new modules `prepared.py`, `test_spec.py`, `stat_registry.py`,
`question_map.py`, `calibration/`), plus call-site changes in `group_stats_panel.py`, `ask_panel.py`,
`coprimary.py`, and the result-persistence keys in `core/app_state.py` / `targeting/targeting_session.py`.

**One-line thesis.** The statistical *methods* in this repository are strong. The *plumbing into them* —
which matrix, prepared how, tested with which statistic, at what actually-achieved error rate — is
implicit, duplicated, and unverified. This plan makes all four of those things **declared data** that
travels with every result, and makes the fourth (achieved α) a standing test category.

---

## Part 0 — What I verified against the code (and what has changed since the brief)

Every claim below was checked in this worktree at `912183c`. Two of the four defects were fixed in the
last 48 hours; **their structural causes were not**, which is what this plan addresses.

### Defect 1 — the co-primary RAW arm was never despiked

**Real, and FIXED as of `e72c952` / `0216e84` (2026-07-21).** `analysis_ingest.spike_excluded_means`
(`src/raman/analysis/analysis_ingest.py:47`) is now the single point-level cosmic-ray exclusion, applied
before the per-cell mean is formed (`:251-261`), and `coprimary.raw_coprimary_matrix` re-sources the
affected rows through it (`src/raman/analysis/coprimary.py:88-95`). The notebook records the impact:
the raw arm went from **0 of 668** significant wavenumbers to **599 of 668**.

**The structural cause is still present.** The fix works by *two code paths agreeing to call one helper*,
not by there being one path. Three separate things still independently reconstruct "the analysis matrix":

| Path | Where | What it produces |
|---|---|---|
| preprocessed arm | `analysis_ingest.build_art_from_merged` → `art["spectra"]` | cropped, despiked-by-repair, background-subtracted, baselined, L2 |
| raw arm | `coprimary.raw_coprimary_matrix(br, ids, wn, bg)` | re-joins `br.spectra`, re-subtracts background, re-derives the crop by `searchsorted`, patches spike rows |
| sensitivity arm | `group_stats.sensitivity(raw_full, raw_wn_full, …)` | variant preprocessors applied to the raw arm's *uncropped* output |

Three reconstructions of one quantity, kept consistent by comment and by test rather than by construction.

### Defect 2 — `coprimary.py` re-joins `br.spectra` directly

**Confirmed, still true today.** `src/raman/analysis/coprimary.py:80`:

```python
full_X = np.asarray(br.spectra, dtype=float)[rows]   # fancy index: a copy, safe to rewrite
```

This is a second source of truth for a matrix the ingest choke-point already produces. Concretely it means:

- **The raw arm bypasses the choke-point.** `build_art_from_merged` is where exclusion, the frozen-labels
  refusal (`analysis_ingest.py:238-242`), and `RamanDataset.validate_or_raise` (`:405-406`) live. The raw
  arm re-derives its matrix from `br` and touches none of them. It is correct today only because the
  callers happen to pass `ids` that already came through the choke-point.
- **The art already carries exactly the right thing and it is being ignored.** `art["spectra_raw"]`
  (`analysis_ingest.py:284`) *is* the background-subtracted, spike-excluded, pre-preprocessing per-cell
  means; `art["wn_raw"]` is its native axis; `round_filter.filter_art` correctly subsets both
  (`round_filter.py:104-114`). `RamanDataset.X_raw` / `.wn_raw` are typed fields
  (`session/raman_dataset.py:57,59`). The raw arm reconstructs, from a different source, a matrix that is
  already sitting in the dataset it was handed.
- **Two live divergence risks that no test would catch at runtime.**
  1. **Background.** The raw arm subtracts `st["background_spectrum"]` (`group_stats_panel.py:208`,
     `ask_panel.py:245,425`), a *runtime-only* `AppState` field with exactly one writer
     (`app/explore_window.py:1597`) and no load-path reset until `targeting_session.py:1189` was added.
     The preprocessed arm's background is `mean_blank_spectrum(point_spectra) if recipe.background_on`.
     These are the same vector **only if the build that wrote the field is the build that produced the
     art currently on screen.** `spectra_raw` needs no such coincidence — it is already subtracted.
  2. **Despike threshold.** `raw_coprimary_matrix`'s `spike_threshold` defaults to
     `DESPIKE_THRESHOLD_DEFAULT` (`coprimary.py:48`) and **no caller passes it**. If
     `configs/config.yaml:55` ever moves off 7.0, the preprocessed arm follows the config and the raw arm
     silently does not. The only guard is a unit test asserting the shipped config still equals the
     default (`test_coprimary.py:252`) — a tripwire, not a fix.
- **The arms can still land on different rows.** `permutation_test` drops non-finite rows *independently
  per arm* (`group_stats.py:260-263`); `spearman_perm` does the same (`correlation.py:72-74`). The
  correlate path even has a UI string for it: `"⚠ raw/preprocessed used different cell counts"`
  (`ask_panel.py:485`). Same n is not guaranteed, only usually observed.

### Defect 3 — the choice of statistic is hardcoded

**Confirmed.** `group_stats.permutation_test` (`group_stats.py:207`) computes the Welch statistic
unconditionally (`:293`); there is no parameter for it. `paired_permutation_test` (`:556`) hardcodes the
sign-flip mean. `correlation.spearman_perm` (`correlation.py:66`) hardcodes Spearman ρ. `seed=0` is
hardcoded at every one of the five call sites (`group_stats_panel.py:219,243,250`;
`ask_panel.py:248,262,428,443,604,707,819`). The *correction* is user-selectable but only post hoc — the
result object carries all three masks and `_gs_sig_mask` picks one afterwards
(`napari_explorer.py:310`).

**The consequence that matters most.** Because the statistic is not declared, nothing checks whether the
statistic is *legal* for the correction it is paired with. That pairing is precisely what broke: the
notebook's own analysis shows the max-statistic FWER null on an **unnormalised, native-scale** statistic
is hijacked by the loudest bands — the per-permutation `max|delta|` landed on ~92–100 of 668 wavenumbers,
concentrated at 2936 and 1093 cm⁻¹, scoring **0.0000** power among 434 true nulls where `max|t|` scored
0.0467. That is a *statistic × correction compatibility* rule, and today it exists only as prose.

**And it is still violated in shipped code.** `paired_permutation_test` — the nuclear-vs-cytoplasm test —
uses `obs = deltas.mean(0)`, a native-scale, non-pivotal statistic, and feeds it to the *same*
max-statistic FWER (`group_stats.py:589,608,618`). The sign-flip null is exact under sign-symmetry, so
this is not the Janssen anti-conservatism; it is the **other** half of the same defect: the loud-band
hijack that makes the quiet fingerprint region structurally unreachable. The 2026-07-21 entry states the
paired test was "deliberately untouched" — correct as scoped, but it leaves a shipped scientific result
running the exact pathology that was just diagnosed and fixed next door.

### Defect 4 — nothing checked that the stated α was the achieved α

**Confirmed as a category gap, with exactly one instance now closed.**
`test_group_stats.py:126` (`test_studentized_fwer_is_near_nominal_where_the_mean_difference_is_liberal`)
is a genuine H0-true calibration test at the real group sizes (1908 vs 136, SD ratio 1.2278), asserting
achieved FWER < 1.8α for the studentized statistic and > 2α for the mean difference. It was written by
hand for one statistic, as part of the fix.

**No other test in the repository measures an achieved error rate.** Searched: `test_correlation.py` has
8 tests, none of them calibration. `test_group_stats.py`'s equivalence tests check behaviour
(`test_underpowered_study_cannot_declare_equivalence`) but never the TOST error rate. The paired test has
`test_paired_permutation_null_is_quiet` — a single-draw sanity check, not a rate. So:

| Shipped test | Statistic | Scale | Correction | Calibration measured? |
|---|---|---|---|---|
| `permutation_test` (two-group) | Welch t | unitless | max-stat FWER, perm-FDR | **FWER yes** (CI-sized + full-size in docstring). **FDR: no.** |
| `paired_permutation_test` (nuc/cyt) | mean of paired deltas | **native** | max-stat FWER, perm-FDR | **No** |
| `spearman_perm` (correlate) | Spearman ρ | unitless [-1,1] | max-stat FWER, perm-FDR | **No** |
| `equivalence_test` (TOST) | percentile-bootstrap CI on delta | native | none (per-wn, uncorrected) | **No** |
| `paired_equivalence_test` | percentile-bootstrap CI on paired mean | native | none | **No** |

The TOST arms are the ones I would bet on failing: a **percentile** bootstrap CI has only first-order
coverage accuracy, and TOST inverts the CI, so under-coverage translates directly into declaring
equivalence too often — the anti-conservative direction, on the test whose entire purpose is to make a
positive claim of sameness.

### Two additional findings, not in the brief

- **F1 — `n_perm` interacts with `alpha` and nothing checks it.** `fwer_threshold = np.quantile(null_max,
  1-alpha)` (`group_stats.py:137`) at the panel default `n_perm=5000` and `alpha=0.001` (the spin box
  minimum, `group_stats_panel.py:45`) estimates a threshold from the top 5 draws. Worse, the empirical
  p-floor is `1/(n_perm+1)`, so at `n_perm=200` (the spin minimum) the smallest attainable p is 0.00498 —
  **greater than α** for any α below that. The UI lets the operator select a combination in which
  rejection is arithmetically impossible, and says nothing.
- **F2 — the two panels have already drifted.** Group Stats offers a "Fluorescence Gate" grouping mode and
  a preprocessing-sensitivity arm; Ask's Compare template offers neither. Ask offers TOST equivalence and
  nuclear-vs-cytoplasm; Group Stats offers neither. They call the same `permutation_test` with the same
  `seed=0`, so today they agree numerically — but nothing enforces it, and the two `_compute` blocks are
  independent near-copies (`group_stats_panel.py:216-252` vs `ask_panel.py:246-263`).

---

## Part 1 — Design

Four objects, one new layer. The layering after this plan:

```
band_results  ──►  analysis_ingest.build_art_from_merged(BuildRecipe)  ──►  art / RamanDataset
                        [choke-point: exclusion, spike policy, validate]
                                              │
                                              ▼
                            prepared.prepare_arms(dataset, policies, scope)
                        [ONE prepared-data contract: PreparedData per arm, shared rows]
                                              │
                        ┌─────────────────────┴─────────────────────┐
                        ▼                                           ▼
        stats_engine.run(TestSpec, PreparedData)         ml/splits.assemble(MLRunSpec, PreparedData)
              [statistic × null × correction,                   [train/test partition,
               from the registry, calibrated]                    LOBO grouping, leak guard]
```

`BuildRecipe` answers *"what data exists"*. `PreparationPolicy` answers *"how was it made analysable"*.
`TestSpec` answers *"what question was asked of it, how"*. The three signatures compose.

---

### 1A. ONE prepared-data contract — `src/raman/analysis/prepared.py`

**Principle (copied deliberately from `BuildRecipe`): completeness by construction.** To make an analysis
use a new preparation input you must add it to `PreparationPolicy`, which automatically adds it to the
policy token, which is stored on every result. A preparation input cannot be silently forgotten, and two
arms cannot be prepared differently without the difference being visible in their tokens.

```python
# src/raman/analysis/prepared.py

PREPARE_CONTRACT_VERSION = "prepare-1"   # bumped when the MEANING of a field changes

@dataclass(frozen=True)
class PreparationPolicy:
    """Everything that turns stored per-cell data into an analysis matrix, declared as data.

    `arm` is a label, not a switch: every field below is explicit, so "raw" is not a code path,
    it is `baseline="none", denoise="none", normalize="none", despike="exclude"`.
    """
    arm: str                      # "preprocessed" | "raw" | "variant:arpls_no_l2" | …  (label only)
    source: str                   # "X" (art['spectra']) | "X_raw" (art['spectra_raw']) | "recompute"
    crop: tuple | None            # (lo_cm1, hi_cm1) or None
    despike: str                  # "repair" | "exclude" | "off"
    despike_threshold: float
    spike_policy: str             # analysis_ingest.SPIKE_POLICY_ID — the exclusion RULE's identity
    background: str               # "measured_blank" | "none"
    baseline: str                 # "arpls" | "imodpoly" | "none"
    baseline_params: tuple        # (("lam", 1e5), ("p", 0.01), …) sorted
    denoise: str                  # "savgol:w=…,p=…" | "none"
    normalize: str                # "l2" | "none"
    aggregation: str              # "preprocess_of_mean" | "mean_of_preprocess"   (Decision #1)
    grid: str                     # "native" | "canonical:<grid_id>"  (pooled cross-well)
    grid_max_residual_cm1: float  # 0.0 on native; the recorded resample residual otherwise
    contract_version: str = PREPARE_CONTRACT_VERSION

    def token(self) -> str:       # f"{arm}:{sha256(canonical_json(asdict))[:16]}"
        ...
```

Note what is deliberately *in* the policy:

- **`aggregation`.** Decision #1 (`planning-gaps-and-decisions.md` REG #1, still `HERB`/★) is the
  `preprocess(mean)` vs `mean(preprocess)` A/B. This plan does **not** decide it. It makes it
  *expressible*: two policies differing in one field, one `TestSpec` naming both as arms, and the answer
  recorded on the result. That converts an untracked inconsistency (`analysis_ingest` uses
  `preprocess(mean)`; `nucleus_points.paired_cell_deltas` uses `mean(preprocess)`) into a declared,
  hashed, comparable difference. **This is the single highest-value thing this contract buys**, beyond
  fixing the co-primary arms.
- **`spike_policy`.** Already a `BuildRecipe` field (`build_recipe.py:114`); it belongs in the
  preparation policy too, because the raw arm's exclusion is a *preparation* decision, not a build one.
- **`grid` / `grid_max_residual_cm1`.** Empty (`"native"`, `0.0`) until pooled cross-well analysis exists.
  Reserved now so a pooled result is distinguishable from a single-well one by its token alone.

```python
@dataclass(frozen=True)
class PreparedData:
    X: np.ndarray                 # (n_rows, n_wn) float64 — THE analysis matrix
    wn: np.ndarray                # (n_wn,) float64
    ids: np.ndarray               # (n_rows,) int64 — obs names, row-aligned to X
    row_meta: dict                # {"round_id","batch_id","well_id","experiment_id","group"} → (n_rows,)
    policy: PreparationPolicy
    excluded_points: dict         # {cid: (sub, …)} — the cosmic-ray audit for THIS matrix
    n_rows_dropped: int           # non-finite rows removed (SHARED across arms — see below)
    dropped_ids: tuple            # which ones, so a co-primary caption can name them
    source_signature: str         # the art's built_from (BuildRecipe.signature()) it came from

    def token(self) -> str:
        """sha256 over (source_signature, policy.token(), ids-digest, wn-digest).
        Deliberately NOT over X's bytes: X is a pure function of those four, so hashing the
        matrix would be ~11 MB of sha256 per run to learn nothing new — the same argument
        BuildRecipe makes for its pre-computed cheap tokens (build_recipe.py:116-120)."""
```

**The two entry points.** Panels call only the second.

```python
def prepare(dataset: RamanDataset, policy: PreparationPolicy, *,
            cell_ids=None, row_mask=None) -> PreparedData:
    """Produce the analysis matrix for ONE arm. `cell_ids` subsets and ORDERS rows (id-join;
    raises on a miss — never mispair, the rule coprimary.py:78-79 already enforces)."""

def prepare_arms(dataset: RamanDataset, policies: Sequence[PreparationPolicy], *,
                 cell_ids=None) -> dict[str, PreparedData]:
    """Prepare several arms over the SAME rows. THE co-primary assembly point.

    The finite-row mask is the INTERSECTION across arms, computed once and applied to all of
    them, so the arms are on identical cells by construction. Today each arm drops its own
    non-finite rows inside permutation_test / spearman_perm, so an arm-vs-arm disagreement
    cannot be distinguished from a different sample (ask_panel.py:485 papers over this with a
    warning string). Returns {policy.arm: PreparedData}; every value has the same `ids`."""
```

**How each arm is produced (all three through `prepare`):**

| `policy.source` | Implementation |
|---|---|
| `"X"` | `dataset.X`, `dataset.wn`. **Asserts** `policy == policy_from_preprocessor(pre, arm="preprocessed")` for the preprocessor the art was built with — refusing a policy/art mismatch rather than silently reporting the wrong policy. |
| `"X_raw"` | `dataset.X_raw[:, kept]`, `dataset.wn_raw[kept]` where `kept = np.searchsorted`-derived from `policy.crop` **and then asserted** `np.array_equal(dataset.wn_raw[kept], dataset.wn)`. A *checked* derivation, not a trusted one. |
| `"recompute"` | `variant_preprocessor.fit_transform(dataset.X_raw, dataset.wn_raw)` — the sensitivity arm, unchanged in behaviour but now policy-declared. |

**What this deletes.** `coprimary.raw_coprimary_matrix` becomes a thin deprecated shim delegating to
`prepare(..., source="X_raw")` and is removed one release later. `st["background_spectrum"]` stops being
read by any analysis panel (three call sites), because `X_raw` is already background-subtracted with
exactly the vector the build used. The `spike_threshold` default-drift tripwire becomes unnecessary,
because the exclusion happened at the choke-point and its identity rides in `policy.spike_policy`.

**Behaviour changes this introduces (each needs a notebook methods note):**

1. **The raw arm becomes float32-sourced.** `X_raw` is stored `float32` (`analysis_ingest.py:38,284`);
   `br.spectra` is float64. The existing float32 proof (`tools/prove_float32_storage.py`) covered the
   *preprocessed* matrix and showed `fwer_sig`/`fdr_sig` bit-identical. **It must be re-run for the raw
   arm** — that is Task 1.5, and it is a gate, not a formality.
2. **Shared row-dropping.** Arms may now report a *smaller* common n than one of them did alone. This is
   a correctness improvement (co-primary comparability) and a reported-n change; it must be stated.
3. **The raw arm becomes round-view-aware.** `filter_art` already subsets `spectra_raw`
   (`round_filter.py:104-107`), while `raw_coprimary_matrix` reads unfiltered `br`. Under a round view the
   two agree today only because the caller passes filtered ids. After this change the agreement is
   structural.

---

### 1B. `TestSpec` — `src/raman/analysis/test_spec.py`

Modelled directly on `BuildRecipe` (`build_recipe.py`), including its two proven mechanisms: a
`signature()` built from a canonical sorted-key JSON payload, and a **static AST/symtable purity guard**
(`test_build_recipe_purity.py`) that structurally forbids the runner from reaching outside the spec.

```python
STATS_ENGINE_VERSION = "stats-engine-1"

@dataclass(frozen=True)
class TestSpec:
    # --- the question ---
    question: str            # question_map key: "two_group_difference" | "two_group_equivalence"
                             # | "paired_region_difference" | "paired_region_equivalence"
                             # | "continuous_association" | "ordered_trend"
    grouping: tuple           # canonical: (("kind","named_groups"),("a","Live"),("b","Dead"))
                              #        or (("kind","fl_gate"),("a","FL-"),("b","FL+"))
                              #        or (("kind","continuous"),("variable","Storage days"))
    tail: str                 # "two_sided" | "increase" | "decrease"

    # --- how it is tested ---
    statistic: str            # stat_registry key: "welch_t" | "sign_flip_mean" | "spearman_rho" | …
    null: str                 # "label_permutation" | "sign_flip" | "pairing_permutation" | "bootstrap"
    correction: str           # "maxstat_fwer" | "perm_fdr" | "uncorrected"
    alpha: float
    n_perm: int
    n_boot: int
    seed: int
    margin: tuple | None      # TOST only: (("kind","cohens_d"),("value",0.2))

    # --- on what data ---
    arms: tuple               # ("preprocessed", "raw") — the CO-PRIMARY declaration, ordered
    policy_tokens: tuple      # (("preprocessed","preprocessed:ab12…"), ("raw","raw:cd34…")) sorted
    dataset_tokens: tuple     # (arm, PreparedData.token()) — binds the spec to actual matrices
    unit: str                 # the exchangeable unit: "cell" | "round" | "well" | "batch"
    unit_reason: str          # why: "single well, single round → cell is the only unit"
    scope: tuple              # (("experiment_id",…),("well_ids",(…)),("round_view",…),("batch_ids",(…)))
    excluded_ids: tuple       # cells excluded that were otherwise in scope

    engine_version: str = STATS_ENGINE_VERSION

    def signature(self) -> str:   # f"{question}:{sha256(canonical_json(payload))}"
```

```python
@dataclass(frozen=True)
class TestResult:
    spec: TestSpec
    per_arm: dict             # {arm: PermResult | EquivResult | CorrResult}
    n_by_arm: dict            # {arm: (n_a, n_b)} — equal by construction after prepare_arms
    calibration: dict         # {"record_id": …, "achieved_alpha": 0.048, "measured_at": "2026-07-21",
                              #  "n_rep": 2000, "commit": "912183c"}  — see §1D
    warnings: tuple           # non-dismissible: replication, min-attainable-p, degenerate wn count
    computed_at: str
    git_commit: str
```

**Why the spec carries `dataset_tokens` as well as `policy_tokens`.** The policy says *how* the matrix was
made; the dataset token says *which* matrix it actually was (it folds in `source_signature`, i.e. the
`BuildRecipe.signature()`). With both, a stored result answers "was this computed on the same data as that
other result?" without re-deriving anything. That is the property the ML manifest needs too (§2).

**The purity guard.** `test_test_spec_purity.py`, modelled line-for-line on
`test_build_recipe_purity.py:47-60`:

```python
def test_run_takes_only_the_spec_and_the_prepared_arms():
    assert list(inspect.signature(engine.run).parameters) == ["spec", "arms"]

def test_run_reads_no_data_global_outside_allowlist():
    # symtable, recursing into genexpr/lambda child scopes (the PEP 709 blind spot the
    # existing guard documents at test_build_recipe_purity.py:34-42)
```

This is what makes "a new inference input cannot be forgotten" structural rather than aspirational, and it
is the specific mechanism that already works in this repo.

---

### 1C. The statistic registry — `src/raman/analysis/stat_registry.py`

The registry is where **defect 3 and defect 4 stop being independent problems.** A statistic is registered
with the metadata that determines which corrections are legal for it and which calibration record
certifies it.

```python
@dataclass(frozen=True)
class Statistic:
    key: str
    compute: Callable         # (X, design) -> (n_wn,) signed observed statistic
    permute: Callable         # (X, design, rng) -> (n_wn,) one null draw of the SAME statistic
    valid_nulls: tuple        # ("label_permutation",) — which resampling schemes it is valid under
    scale: str                # "native" | "unitless"
    pivotal: bool             # asymptotically pivotal (studentized)?
    effect: str               # the companion native-units effect size: "mean_diff" | "rank_biserial" | …
    citation: str             # "Janssen 1997; Chung & Romano 2013"
    notes: str

@dataclass(frozen=True)
class Correction:
    key: str
    requires_pivotal: bool    # max-stat FWER over wavenumbers: True
    requires_common_scale: bool
    apply: Callable
```

**The compatibility rule, as executable code:**

```python
def check_compatible(stat: Statistic, corr: Correction, null: str) -> None:
    if null not in stat.valid_nulls:
        raise StatSpecError(...)
    if corr.requires_common_scale and stat.scale != "unitless":
        raise StatSpecError(
            f"correction {corr.key!r} takes a MAXIMUM over wavenumbers; statistic {stat.key!r} is "
            f"on a NATIVE scale, so the max-null is dominated by the loudest bands and the quiet "
            f"fingerprint region cannot clear the resulting threshold. Measured on this dataset: "
            f"max|delta| touched ~92-100 of 668 wavenumbers and scored 0.0000 power among 434 true "
            f"nulls where max|t| scored 0.0467. Use a studentized statistic, or a per-wavenumber "
            f"correction. (RESEARCH_NOTEBOOK.md 2026-07-21)")
```

**Initial registry contents, and what the rule immediately says about them:**

| key | scale | pivotal | valid nulls | max-stat FWER legal? |
|---|---|---|---|---|
| `welch_t` | unitless | yes | label_permutation | ✅ |
| `mean_diff` | native | no | label_permutation | ❌ refused — *this is the pre-2026-07-21 statistic; registering it and refusing it is what makes the regression impossible* |
| `sign_flip_mean` | native | no | sign_flip | ❌ **refused — and this is SHIPPING TODAY** (`paired_permutation_test`) |
| `studentized_sign_flip` | unitless | yes | sign_flip | ✅ — the replacement (`mean/ (sd/√n)` per wavenumber, both recomputed per sign draw) |
| `spearman_rho` | unitless | (rank-based, bounded) | pairing_permutation | ✅ — but see the caveat below |
| `tost_ci` | native | n/a | bootstrap | n/a (per-wn, uncorrected — must be *labelled* so, as `ask_panel` already does in prose) |

**The `sign_flip_mean` finding is the plan's first real deliverable.** The rule, applied to shipped code,
immediately flags the nuclear-vs-cytoplasm test. That is not a hypothetical: it is a scientific result the
operator has already built and can run. **Landing the registry without a migration path would break it**,
so §3 Phase 2.2 ships the check in warn-only mode first, Phase 3.3 studentizes the paired test, and only
then does the check become a hard refusal. Refusing before providing the replacement would be the wrong
order.

**The `spearman_rho` caveat (stated, not resolved).** ρ is bounded on [-1,1], so the max-stat null is not
scale-hijacked the way `mean_diff` is. But it is not *variance*-homogeneous across wavenumbers either: a
band with heavy tie structure has a lower-variance ρ under the null than a band without, so the max-null
is still dominated by the low-tie columns. Whether that matters on real spectra is an **empirical
question I cannot answer from the code**, and Phase 0 measures it before Phase 3 decides. Flagging it as
`requires_common_scale`-borderline rather than asserting either way.

---

### 1D. Calibration as a standing test category — `src/raman/analysis/calibration/`

```
src/raman/analysis/calibration/
    __init__.py
    generators.py        # H0-true and H1 data generators
    harness.py           # measure_error_rate(...) -> CalibrationMeasurement
    records.json         # COMMITTED full-size measurements (the durable evidence)
    test_calibration.py  # @pytest.mark.calibration — CI-sized sentinels
    test_records.py      # completeness + staleness of records.json (fast, always runs)
```

**Generators.** Parameterised by the real nuisance structure, taken from measurement not invention:

```python
def h0_two_group(n_a=1908, n_b=136, sd_ratio=1.2278, n_wn=668, rho_wn=0.0, seed=0)
def h0_paired(n_cells, n_wn, sd_profile)          # sign-symmetric differences
def h0_continuous(n, n_wn, x_dist)                # x independent of every spectrum
def h1_planted(base_generator, bands, effect_size) # for the POWER half
def h0_from_real_shape(art_fixture)               # permute labels on real spectra: the null is
                                                   # true by construction, the covariance is real
```

`h0_from_real_shape` matters most: the correlation structure of 668 wavenumbers is what makes the
family-wise rate collapse toward the per-test rate (the notebook's 0.105-vs-0.162 observation). A Gaussian
generator with `rho_wn=0` measures the wrong regime.

**The harness:**

```python
@dataclass(frozen=True)
class CalibrationMeasurement:
    spec_key: str            # f"{statistic}|{null}|{correction}|{tail}"
    nominal_alpha: float
    achieved_alpha: float
    ci95: tuple              # Clopper-Pearson on n_rep binomial trials
    n_rep: int
    n_perm: int
    generator: str
    generator_params: tuple
    power_at_planted: float  # the NON-TRIVIALITY half — see below
    measured_at: str
    commit: str
    runtime_s: float

def measure_error_rate(spec, generator, n_rep, *, planted=None) -> CalibrationMeasurement
```

**Two assertions per registered test, not one.** A test that never rejects passes any type-I check.
So every calibration entry asserts **both**:

1. **Size.** `achieved_alpha <= nominal_alpha` within the Clopper–Pearson upper bound at `n_rep`.
   (One-sided: conservative is acceptable and should be *reported*, not failed; anti-conservative is the
   defect.)
2. **Non-triviality.** `power_at_planted >= floor` on an `h1_planted` generator with an effect the
   operator would care about.

**Equivalence (TOST) calibrates the other error.** Under a true difference *exactly at the margin*, the
rate of declaring equivalence must be ≤ α. That is the correct target for a TOST and it is what would
catch percentile-bootstrap under-coverage.

**FDR calibrates the realized FDR.** Under a configured mixture (say 90% true nulls, 10% planted), assert
`E[V/max(R,1)] <= alpha`. `perm_fdr` currently has no test of this at all.

**The two-tier structure (this is the part that makes it sustainable).**

- `records.json` holds **full-size** measurements (n_rep ≥ 2000): expensive, run deliberately, committed
  with a commit hash and a date. This is the durable scientific evidence, and it is the mechanism that
  turns the notebook's hand-run simulations into a maintained artifact instead of prose.
- `test_calibration.py` holds **CI-sized sentinels** (`@pytest.mark.calibration`, target ≤ 60 s total,
  excluded from the default fast suite via `-m "not calibration"`, run in CI on a nightly/PR-to-stats
  path). Each asserts loosely (e.g. `achieved < 1.8 * nominal`, the tolerance already chosen at
  `test_group_stats.py:157`) — enough to catch a broken statistic, not enough to be flaky.
- `test_records.py` is **fast and always runs**. It asserts:
  - every `(statistic, null, correction, tail)` combination reachable through `question_map` has a record;
  - no record's `commit` predates the last edit to `stat_registry.py` / `group_stats.py` /
    `correlation.py` (an **AST-hash pin**, the mechanism the M4 doc already specifies as guard G1 —
    `2026-07-20-m4-swap-cost-measurement-and-rescope.md:120-123`);
  - every record's `achieved_alpha` upper CI bound ≤ its `nominal_alpha`.

**That third file is the actual answer to defect 4.** Adding a statistic without a calibration record
fails CI. Editing a statistic without re-measuring fails CI. Neither can happen silently, which is
precisely what happened for over a year.

**Reporting.** `TestResult.calibration` carries the record for the spec that produced it, so a saved
result states its own achieved error rate. A figure caption can say "max-stat FWER, nominal α = 0.05,
measured achieved α = 0.048 (95% CI 0.039–0.058, n = 2000, commit 912183c)". That is a claim no current
result can make.

---

### 1E. ONE question-type → test mapping — `src/raman/analysis/question_map.py`

```python
@dataclass(frozen=True)
class QuestionType:
    key: str
    label: str                    # operator-facing: "Is there a difference between two groups?"
    default_statistic: str
    allowed_statistics: tuple
    default_null: str
    allowed_corrections: tuple
    default_arms: tuple           # ("preprocessed", "raw")
    grouping_kinds: tuple         # ("named_groups", "fl_gate")
    needs_margin: bool
    unit_rule: str                # "coarsest_present"
    interpretation: str           # the ask_summary template key

QUESTION_TYPES: dict[str, QuestionType] = {...}

def spec_for(question, *, grouping, arms, alpha, n_perm, n_boot, seed, tail,
             scope, unit, excluded_ids, policy_tokens, dataset_tokens,
             statistic=None, correction=None, margin=None) -> TestSpec:
    """THE single constructor. Validates against the QuestionType, resolves defaults, and calls
    stat_registry.check_compatible before returning. Both panels use this; neither constructs a
    TestSpec directly (guarded statically — see below)."""
```

**The anti-drift guard, which is the whole point of this piece:**

```python
def test_group_stats_and_ask_produce_identical_specs_for_the_same_question():
    """Drive both panels headlessly with the same inputs (named groups A/B, N=5000, alpha=0.05,
    FWER) and assert spec_gs.signature() == spec_ask.signature()."""

def test_no_panel_constructs_a_TestSpec_directly():
    """symtable/AST over group_stats_panel.py + ask_panel.py: `TestSpec(` must not appear;
    the only constructor is question_map.spec_for. Mirrors test_build_recipe_purity's approach."""
```

Finding F2 (the panels have already drifted in *offerings*) is resolved by the map expressing the union:
`two_group_difference` gains `grouping_kinds=("named_groups","fl_gate")` and a `sensitivity` arm option,
and both panels render from the map. What each panel *shows* can still differ; what it *computes* cannot.

---

## Part 2 — How this relates to future work

### 2A. The ML pipeline — `TestSpec` and the ML run manifest are **siblings over a shared base**

The ML tab spec (`specs/2026-07-15-ml-tab-design.md` §13) already defines "a single governed ML-dataset
assembly step — the analog of `analysis_ingest`" and (§11) a run manifest. The question is whether that
manifest and `TestSpec` are one object.

**Recommendation: a shared base `RunSpec`, two distinct payloads. Not one object; not unrelated.**

```python
# src/raman/analysis/run_spec.py
@dataclass(frozen=True)
class RunSpec:
    """What ANY analysis run — inferential or predictive — must record to be reproducible."""
    engine_version: str
    scope: tuple                  # experiment/well/round/batch selection
    unit: str                     # the exchangeable/grouping unit, resolved by ONE rule
    unit_reason: str
    policy_tokens: tuple          # arm -> PreparationPolicy.token()
    dataset_tokens: tuple         # arm -> PreparedData.token()
    excluded_ids: tuple
    seed: int
    def signature(self) -> str
```

`TestSpec` = `RunSpec` + `{question, grouping, statistic, null, correction, alpha, n_perm, n_boot, tail,
margin}`.
`MLRunSpec` = `RunSpec` + `{task, model_key, hyperparameters, split_kind, fold_assignment_hash,
label_source, ssl_pretrain_ref, metrics}`.

**Justification, concretely:**

1. **The shared half is load-bearing and must not fork.** If the ML pipeline resolves "which cells, which
   preparation, which grouping unit" separately from the stats engine, then a Group-Stats figure and a
   model trained "on the same data" can be on different matrices — the exact class of failure this whole
   plan exists to close, reappearing one layer up. `dataset_tokens` equality is the machine-checkable
   statement "these two results are on the same matrix", and it only works if one object owns it.
2. **The divergent half is genuinely divergent.** Inference records a null and a correction; estimation
   records folds and hyperparameters. A merged object would be ~60% `None` in each direction, and every
   reader would need to know which half applies. Worse for archiving: bumping the ML manifest schema
   (which will happen often — the ML spec has a whole deep-model phase ahead) would move the signature of
   every archived *stats* result. Separate payloads, shared base, independent version stamps.
3. **The layering already exists in the ML spec and this makes it real.** §13's split choke-point becomes
   `ml/splits.assemble(spec: MLRunSpec, prepared: PreparedData) -> Partition`. Its inputs are
   `PreparedData` — so "preprocessing, scaler, feature selection, HPO, and SSL pretraining all draw the
   same train/test split" (§13) is enforceable because they all draw from one `PreparedData` and one
   `Partition`.
4. **`unit` is the single shared rule and it is the honesty mechanism.** `unit_for(scope)` returns the
   coarsest grouping present (well ⊃ round ⊃ batch), per the accepted resolution
   (`planning-gaps-and-decisions.md`, 2026-07-20, Gap #20). The stats side uses it as the **permutation
   unit**; the ML side uses it as the **CV grouping unit**. One function, two consumers, one doctrine.
   Today `batch_grouping.n_batches` (`batch_grouping.py:44`) already excludes `LEGACY_BATCH` from the
   count so a legacy well reports 0 identified batches — the refusal primitive exists; this gives it one
   caller-facing rule.

**The `n_batches == 1` refusal, applied to the stats side.** The ML spec refuses a "generalization" metric
at one batch. The exact analogue for stats: when the compared groups come from one batch, the result is
`warnings += ("single batch: within-prep, not generalizable",)` and the **caption is persistent, not a
toast** (`2026-07-20-plate-plan-codebase-review.md` recommendation 13). `TestResult.warnings` is a field
of the saved result, so it travels into the export by construction — which is exactly what a dismissible
toast cannot do.

### 2B. The Experiment/plate model — what "prepared data" means across wells

**The unit of preparation is the WELL**, because the preprocessor is fitted per-well (its crop comes from
that well's wavenumber axis; `RamanPreprocessor.fit` at `preprocess.py:196-212`) and the background is
that well's measured blank. Pooling is therefore a **join of per-well `PreparedData`**, never a
re-preparation of a concatenated matrix.

```python
def prepare_pooled(handles: Sequence[WellHandle], policy, *, scope) -> PreparedData:
    """Stream per-well PreparedData and concatenate. REFUSES rather than coerces on:
      - policy-token mismatch across wells (different crop/despike/baseline/normalize/aggregation);
      - a wavenumber-axis mismatch whose canonical-grid resample residual exceeds threshold;
      - a scope where one well is round-filtered and another is not, unless declared per-well.
    Emits a PreparedData whose row_meta carries well_id/round_id/batch_id per row and whose
    policy records grid="canonical:<id>" + the max residual actually incurred."""
```

**Four rules, each with a reason:**

1. **Identical policy token, or refuse.** Two wells preprocessed with different crops are not poolable;
   silently intersecting their axes would change the tested window without recording it.
2. **Axis compatibility is a real, present hazard — not a future one.** WITec grating repositioning
   between visits plus per-session `crop_range` means a re-acquired well can already hold rounds on
   offset axes (`2026-07-20-plate-plan-codebase-review.md` recommendation 7: "reachable on real data
   today"). Resolve by resample-onto-canonical-grid with the max residual **recorded in the policy**, and
   a refuse-above-threshold rule. Threshold set from the existing multi-round well (measurement, not
   invention) — that is a Phase-5 task input I cannot supply from code alone.
3. **Background is per-well and stays per-well.** `X_raw` is already each well's own blank-subtracted
   matrix. The pooled policy records `background="measured_blank@per-well"` so a reader knows the raw arm
   pooled across differently-blanked wells — legitimate, but it must be visible.
4. **Round scope is declared per well.** A pooled analysis where well A shows round 2 only and well B
   shows all rounds is a confound. `scope["round_view"]` becomes `{well_id: selection}`, and the default
   (all rounds everywhere) is the only one that needs no caption.

**The permutation unit across wells.** With pooled wells, permuting *cell* labels is pseudoreplication.
The default becomes the coarsest grouping — permute **well** labels. This has a hard arithmetic
consequence that should be a refusal, not a footnote:

```python
def min_attainable_p(n_a_units, n_b_units, tail) -> float:
    """1 / C(n_a+n_b, n_b)  (two-sided: 2 / C(...)). With 3 wells vs 3 wells there are 20 distinct
    relabelings, so the smallest attainable two-sided p is 0.10 — no α below that is reachable, at
    ANY n_perm."""
```

If `min_attainable_p(...) > spec.alpha`, **refuse and explain**: *"with 3 vs 3 wells the smallest
attainable p is 0.10; this design cannot reject at α = 0.05 regardless of how many permutations you run.
Options: add wells, or analyse at the cell level and label the result descriptive-only."* This also closes
finding F1 at the cell level (`n_perm=200` ⇒ p-floor 0.00498 > α = 0.001).

**Memory.** The prepared matrix is small and does **not** need the lazy per-well model. 24 wells × ~2,000
cells × 668 wn × float32 ≈ **128 MB** preprocessed, plus ~196 MB for the uncropped raw arm — ~330 MB
resident, against ~1.5 GB *per well* for the session bundles. So: lazy materialization applies to the well
handles (as the plate plan already specifies); the pooled `PreparedData` is resident. Worth stating
explicitly because it removes a large piece of assumed complexity from the pooled analysis surface.

---

## Part 3 — Migration: landing this without invalidating archived results

**Non-negotiable: no archived result is rewritten, re-signed, or reinterpreted.**

### 3A. Where results live today

`AppState.group_stats_result` (a single dict, `core/app_state.py:169`) and `AppState.ask_results` (a list,
`:171`), both in `SAVABLE_KEYS` (`:33`) and bundled by `targeting_session.py:195,203`. Each payload
already carries a `params` block with `preprocessing`, `grouping`, `correction`, `n_perm`, `alpha`,
`git_commit`, `saved_at`, and (since 2026-07-21) `stat_kind` / `t_stat` / `degenerate_wn` / `n_floored`
(`group_stats_panel.py:389-427`).

### 3B. The mechanism: an era table + an explicit `UNKNOWN` sentinel

New committed file: **`docs/superpowers/specs/2026-07-21-stats-semantics-eras.md`** — a table mapping
commit ranges to the semantics in force:

| Era | Commit range | Two-group statistic | RAW arm despiking | Max-stat FWER calibration |
|---|---|---|---|---|
| `pre-1.a` | … → `cba9599^` | mean difference (native scale) | none | measured 0.108 @ nominal 0.05 |
| `pre-1.b` | `cba9599` → `e72c952^` | Welch t | none | ~nominal |
| `pre-1.c` | `e72c952` → (this plan) | Welch t | point-level exclusion | ~nominal |
| `stats-engine-1` | (this plan) → | declared in the spec | declared in the policy | recorded on the result |

```python
def legacy_spec_from_payload(payload) -> TestSpec:
    """Reconstruct a PARTIAL TestSpec from an archived payload. Every field the payload cannot
    determine is the UNKNOWN sentinel — NEVER a plausible default. Guessing a default is exactly
    the 'silently reinterpreted' failure this migration exists to prevent: a reconstructed spec
    that says alpha=0.05 when the payload never recorded alpha is a fabricated provenance record.
    engine_version = era_for_commit(payload['params'].get('git_commit')) or 'pre-1.unknown'."""
```

`git_commit == "unknown"` (the `except` branch at `group_stats_panel.py:387-388`) → `pre-1.unknown` →
treated as the **oldest** era. Failing safe means assuming the worst-known semantics.

### 3C. What the operator sees

Every loaded result renders with a provenance strip:

- Era `stats-engine-1` → *"Computed 2026-07-22 under stats-engine-1 · Welch t · max-stat FWER, achieved
  α = 0.048 (n = 2000)"*.
- Era `pre-1.c` → *"Computed under superseded semantics (pre-1.c): statistic and preparation match
  current, but achieved α was never measured. Re-run before publishing."*
- Era `pre-1.a` → *"⚠ Computed under superseded semantics (pre-1.a): the two-group statistic was the
  unstudentized mean difference (measured true FWER 0.108 at nominal 0.05) and the RAW arm was not
  despiked (returned 0 of 668 significant wavenumbers). **Regenerate.**"*

This is the notebook's own 2026-07-21 warning ("Any figure or number produced … before today … should be
regenerated") made mechanical instead of a paragraph in a file the operator has to remember to consult.

### 3D. Storage keys

- New key `stats_results: list[dict]`, each `{"spec": {...}, "result": {...}}`, added to `SAVABLE_KEYS`
  and to the `to_persisted`/`from_persisted` round-trip (`app_state.py:196-210`).
- `group_stats_result` and `ask_results` become **read-only legacy keys**: still loaded, still round-trip
  on save so an old session re-saved loses nothing, never written to by new code.
- A reader `stats_results_view(state) -> list[TestResult]` merges: new-key entries as-is, legacy entries
  through `legacy_spec_from_payload`. Panels read only this view.
- **Test discipline note:** these are *routed* fields on the real `AppState`
  (`_KEY_TO_ATTR`-equivalent routing at `app_state.py:196,208`). Every migration test must run against
  the real `AppState`, not a dict — a routed key cannot be popped, only set to `None`, and a plain-dict
  stand-in would pass a test the real object fails.

### 3E. Deprecation sequence for `coprimary.py`

1. Phase 1: `raw_coprimary_matrix` becomes a shim delegating to `prepare(source="X_raw")`, emitting a
   `DeprecationWarning`; every existing test in `test_coprimary.py` (19 tests, incl. the real-`band_09`
   fixture proofs at `:107,213,288`) keeps passing unchanged. **Those tests are the equivalence gate** —
   if the shim changes any of their numbers, the delegation is wrong.
2. Phase 2: panels stop calling it.
3. Phase 4: module deleted; its real-fixture tests migrate to `test_prepared.py` verbatim.

---

## Part 4 — Test strategy

Follows the project discipline: failing test first, watched fail for the right reason; **each production
change mutation-verified separately**, one revert at a time, with the exact message recorded.

### 4A. Named mutations and their expected RED (per phase)

| # | Revert this ONE statement | Expected RED test | Expected message shape |
|---|---|---|---|
| M1 | `prepare_arms` intersects finite rows → back to per-arm dropping | `test_coprimary_arms_have_identical_rows` | `assert n_by_arm['raw'] == n_by_arm['preprocessed']` → `2041 != 2044` |
| M2 | `prepare(source="X_raw")` → back to `br.spectra` | `test_raw_arm_reads_the_dataset_not_the_band_results` | dataset-token mismatch, and a round-view test showing an extra round's cells reappearing |
| M3 | drop `spike_policy` from `PreparationPolicy` | `test_policy_token_moves_when_the_spike_policy_changes` | two distinct policies hash equal |
| M4 | drop `aggregation` from the policy | `test_policy_token_distinguishes_the_two_aggregation_operators` | as above |
| M5 | remove the `wn_raw[kept] == wn` assertion | `test_crop_derivation_is_checked_not_trusted` | no exception raised on a deliberately offset axis |
| M6 | `check_compatible` skips `requires_common_scale` | `test_maxstat_fwer_refuses_a_native_scale_statistic` | `mean_diff` accepted where it must raise |
| M7 | `legacy_spec_from_payload` defaults `alpha` to 0.05 | `test_unknown_legacy_fields_are_UNKNOWN_not_defaults` | `assert spec.alpha is UNKNOWN` |
| M8 | `legacy_spec_from_payload` maps `git_commit="unknown"` to the newest era | `test_unknown_commit_fails_safe_to_the_oldest_era` | banner says current instead of superseded |
| M9 | delete one entry from `records.json` | `test_every_registered_test_has_a_calibration_record` | names the missing `spec_key` |
| M10 | bump `group_stats.py`'s AST hash without re-measuring | `test_calibration_records_are_not_stale` | names the stale record + its commit |
| M11 | `spec_for` skips `check_compatible` | `test_question_map_refuses_an_illegal_statistic_correction_pair` | illegal spec constructed |
| M12 | `min_attainable_p` refusal removed | `test_refuses_an_alpha_below_the_attainable_floor` | 3-vs-3 wells at α=0.05 returns a result |

### 4B. Binding-probe discipline

Per the project's "guards check bindings, not values" rule: every `PreparationPolicy` and `TestSpec`
field-sensitivity test uses **distinct** values, never plausible-but-equal ones. Concretely: probe
`despike_threshold` with 7.0 **and** 6.5, `crop` with (370,3100) **and** (400,3000), `alpha` with 0.05
**and** 0.01, `seed` with 0 **and** 7, in the *same* test — so a token that ignores one field cannot pass
because another field happened to differ.

### 4C. Real-data equivalence gates (these are gates, not formalities)

- **G-A (Phase 1 exit).** On the real `band_09` fixture, `prepare(source="X_raw")` reproduces
  `raw_coprimary_matrix`'s output. `test_coprimary.py:107,173,182,213,288` are the existing proofs;
  they must pass against the shim unchanged.
- **G-B (Phase 1 exit).** The float32 question. Re-run `tools/prove_float32_storage.py`'s method for the
  **raw** arm: assert `fwer_sig` / `fdr_sig` bit-identical between a float64 `br.spectra`-sourced raw arm
  and the float32 `X_raw`-sourced one, on real data, with `delta`/`t_stat` agreeing to ~1e-6 relative.
  **If the significance masks are not identical, Phase 1 stops** and `X_raw` is widened to float64 (or the
  raw arm keeps a float64 path), with the RSS cost measured and recorded. I do not know the answer; the
  preprocessed-arm proof does not transfer, because the raw arm has no baseline subtraction to absorb the
  narrowing and its dynamic range is much larger.
- **G-C (Phase 3 exit).** The `records.json` full-size run on the real dataset shape via
  `h0_from_real_shape`, for every registered combination.

### 4D. Suite hygiene

- New marker `calibration` registered in `[tool.pytest.ini_options] markers` (none are defined today).
  Default suite runs `-m "not calibration"`; a CI job runs the calibration tier.
- `src/test_codebase_metrics.py` length gates: the new modules are small, and both panel `_run`/`_compute`
  blocks **shrink** substantially. Watch for a *downward* pressure on `MAX_FN_LINES` being ratcheted by an
  unrelated later change — record in place that the shrink is intentional headroom.
- `src/test_no_bare_prints.py`: the calibration harness must log via `core.app_logging`, not print, even
  though it is a test-support module.
- The GUI save-session fingerprint golden **will** drift (new `stats_results` key). The notebook's
  2026-07-21 entry already flagged a pending re-bless for `fwer_threshold_t`; fold both into one
  re-blessing, and per the operator's golden-discipline preference, prefer static proofs + the fast suite
  over adding new goldens.
- Per the "boot after construction changes" rule: both panels are rewired here, so
  `gui_capture --scenario coverage` must run at the end of Phase 2 and Phase 4.

---

## Part 5 — Sequencing, gating, effort

Estimates are focused working days for one implementer following the TDD + per-change-mutation discipline
(which roughly doubles naive implementation time; that is priced in).

### Phase 0 — Measure what ships today. **~1 day. Gated on nothing. Do this first.**

Build `calibration/generators.py` + `harness.py` + `records.json` and **measure, without fixing**, the
achieved error rate of all five shipped tests (the table in Part 0, defect 4). Deliverable: a table of
claimed-vs-achieved α, committed, with a notebook entry.

**Why first:** it is the cheapest phase, it is pure measurement, and it *sizes the rest of the plan*.
If `sign_flip_mean` and the TOST bootstrap come back near-nominal, Phase 3.3 shrinks to nothing; if they
come back at 0.10+, they become the highest-priority science fix in the repo and may deserve to jump the
queue ahead of the plumbing. **I genuinely do not know which, and this plan should not pretend to.**

### Phase 1 — The prepared-data contract. **~2.5–3 days. Gated on nothing.**

1.1 `prepared.py`: `PreparationPolicy`, `PreparedData`, `policy_from_preprocessor`, `prepare`. (~1 d)
1.2 `prepare_arms` with the shared finite-row mask. (~0.5 d)
1.3 `coprimary.raw_coprimary_matrix` → deprecation shim; all 19 existing tests green. (~0.5 d)
1.4 Panels call `prepare_arms`; three `st["background_spectrum"]` reads deleted from the analysis path.
    (~0.5 d)
1.5 **Gates G-A and G-B.** (~0.5 d, more if G-B fails)

**Exit:** one function produces every analysis matrix; the co-primary arms are on identical rows by
construction; `spike_threshold` drift is structurally impossible.

### Phase 2 — `TestSpec` + result envelope. **~2 days. Gated on Phase 1.**

2.1 `run_spec.py` (shared base) + `test_spec.py` + `signature()` + the symtable purity guard. (~0.75 d)
2.2 `stat_registry.py` with `check_compatible` in **warn-only** mode. (~0.5 d)
2.3 `engine.run(spec, arms) -> TestResult`; panels build a spec and call it. (~0.5 d)
2.4 `stats_results` storage key + `legacy_spec_from_payload` + the era table. (~0.25 d)
2.5 `gui_capture --scenario coverage`.

### Phase 3 — Calibration as a standing category. **~2 days. Gated on Phase 2 (needs the registry).**

3.1 `test_calibration.py` CI-sized sentinels for every registry entry; `pytest` marker. (~0.5 d)
3.2 `test_records.py`: completeness + AST-hash staleness pin. (~0.5 d)
3.3 **Fix what Phase 0 measured.** Provisionally: studentize the paired sign-flip test
    (`studentized_sign_flip`), and replace the TOST percentile bootstrap with BCa or a studentized
    bootstrap if coverage fails. Then flip `check_compatible` from warn to refuse. (~1 d, **highly
    dependent on Phase 0's numbers**)

**Exit:** achieved α is asserted for every shipped test, and a new statistic cannot ship without one.

### Phase 4 — ONE question→test mapping. **~1.5 days. Gated on Phase 2.**

4.1 `question_map.py` expressing the union of both panels' offerings. (~0.75 d)
4.2 Both panels render controls from the map and construct specs only via `spec_for`. (~0.5 d)
4.3 The two guards: cross-panel spec equality; static "no direct `TestSpec(`" check. (~0.25 d)
4.4 `gui_capture --scenario coverage`.

### Phase 5 — Scope, unit, pooled preparation. **~3–4 days. Gated on plate Phase 1 (well handles).**

5.1 `unit_for(scope)` coarsest-grouping resolver (well ⊃ round ⊃ batch) + `unit_reason` prose. (~0.5 d)
5.2 `min_attainable_p` refusal — **lands early, it also fixes finding F1 at the cell level.** (~0.5 d)
5.3 `prepare_pooled` + the four refusal rules + canonical-grid resample with recorded residual. (~1.5 d)
5.4 Persistent replication caption in `TestResult.warnings`, rendered non-dismissibly and carried into
    exports. (~0.5 d)
5.5 Threshold-setting for the grid residual from the **existing multi-round well** (measurement). (~0.5 d)

### Phase 6 — The ML seam. **~0.5 day of stats-side work. Gated on ML Phase 4.**

`ml/splits.assemble(MLRunSpec, PreparedData) -> Partition` consumes the same `PreparedData` and the same
`unit_for`. Nothing in Phases 0–5 blocks on ML; this is the handshake, not a dependency.

### Explicitly deferred / out of scope

- **Deciding Decision #1** (`preprocess(mean)` vs `mean(preprocess)`). This plan makes it *expressible and
  recordable*; the pre-registered A/B (`2026-07-20-plate-plan-codebase-review.md` item 4) remains a
  separate, operator-gated task. Landing the engine first means the A/B can be run as two policies under
  one spec instead of as a bespoke script.
- Replacing max-stat FWER / permutation-FDR with any other multiplicity method. They are the right
  dependence-agnostic choices under L2 and are not in question.
- Bayesian or mixed-effects alternatives to permutation inference.
- The zarr backend. `PreparedData` is backend-agnostic by construction; zarr is what per-well stores
  migrate onto later, per the accepted decoupling decision.
- Multi-batch acquisition (Decision #3, operator-owned).

**Critical path:** 0 → 1 → 2 → {3, 4} → 5. Phases 3 and 4 are independent of each other. Total for
Phases 0–4 (everything that does not need the plate layer): **~9 days**.

---

## Part 6 — Where I am uncertain

Stated plainly rather than papered over.

1. **Whether the paired sign-flip test and the TOST arms are actually miscalibrated.** I have a mechanism
   argument for both (native-scale max-stat hijack; percentile-bootstrap under-coverage) and no
   measurement. Phase 0 exists to find out before Phase 3.3 commits effort. If they come back near
   nominal, 3.3 shrinks to registering them as `requires_common_scale`-exempt with the evidence attached.
2. **Whether `X_raw`'s float32 storage is safe for the raw arm** (gate G-B). The preprocessed-arm proof
   does not transfer: the raw arm has no baseline removal absorbing the narrowing and a much larger
   dynamic range. If it fails, Phase 1 costs an extra ~200 MB resident or an extra float64 path, and I
   would rather stop and measure than assume.
3. **Whether `spearman_rho` needs studentizing for the max-stat null.** ρ is bounded, so it is not
   scale-hijacked, but it is not variance-homogeneous across wavenumbers under ties either. Empirical
   question; Phase 0 measures it.
4. **The right canonical-grid resample residual threshold.** It must come from the existing multi-round
   well, and I cannot derive it from code. Phase 5.5.
5. **Whether `prepare_arms`' shared row-dropping ever changes a published n.** It should be rare (the
   correlate path's warning string suggests it has been observed at least once), but it *is* a change to
   reported sample size and needs measuring on the real well before it lands, not after.
6. **Whether the operator wants `mean_diff` registered-and-refused at all.** Registering the old statistic
   purely so the registry can refuse it is a deliberate design choice (it makes the regression
   impossible and documents the history in code). The alternative — simply not registering it — is
   simpler but loses the executable explanation. I recommend registering it; this is a judgement call
   worth flagging rather than deciding silently.
7. **Phase-5 gating on plate Phase 1.** I have read the plate plans but not verified the current state of
   the well-handle work on `main`; the M4 rescope doc says the persistence layer is deferred, which may
   move Phase 5 later than the estimate implies.

---

## Appendix — File manifest

**New:**
```
src/raman/analysis/prepared.py                    PreparationPolicy, PreparedData, prepare, prepare_arms
src/raman/analysis/run_spec.py                    RunSpec (shared base for TestSpec / MLRunSpec)
src/raman/analysis/test_spec.py                   TestSpec, TestResult, STATS_ENGINE_VERSION
src/raman/analysis/stat_registry.py               Statistic, Correction, check_compatible, REGISTRY
src/raman/analysis/question_map.py                QuestionType, QUESTION_TYPES, spec_for
src/raman/analysis/stats_engine.py                run(spec, arms) -> TestResult
src/raman/analysis/legacy_results.py              legacy_spec_from_payload, era_for_commit, stats_results_view
src/raman/analysis/calibration/{__init__,generators,harness}.py
src/raman/analysis/calibration/records.json
src/raman/analysis/test_prepared.py
src/raman/analysis/test_test_spec.py
src/raman/analysis/test_test_spec_purity.py       symtable guard (models test_build_recipe_purity.py)
src/raman/analysis/test_stat_registry.py
src/raman/analysis/test_question_map.py
src/raman/analysis/test_legacy_results.py         MUST use the real core.app_state.AppState
src/raman/analysis/calibration/test_calibration.py    @pytest.mark.calibration
src/raman/analysis/calibration/test_records.py        fast: completeness + AST-hash staleness
docs/superpowers/specs/2026-07-21-stats-semantics-eras.md
```

**Modified:**
```
src/raman/analysis/coprimary.py                   -> deprecation shim (Ph1), deleted (Ph4)
src/raman/analysis/group_stats.py                 statistic/permute callables extracted for the registry
src/raman/analysis/correlation.py                 same
src/raman/analysis/group_stats_panel.py           _run/_compute -> spec_for + prepare_arms + engine.run
src/raman/analysis/ask_panel.py                   all four _ask_run_* -> the same
src/raman/core/app_state.py                       + stats_results in SAVABLE_KEYS + persisted round-trip
src/raman/targeting/targeting_session.py          bundle/restore stats_results
pyproject.toml                                    [tool.pytest.ini_options] markers = ["calibration: …"]
RESEARCH_NOTEBOOK.md                              one entry per phase with scientific content (0,1,3,5)
```

**Notebook entries required** (per `CLAUDE.md`, newest first, committed with the code):
Phase 0 — *scientific* (measured error rates of shipped tests). Phase 1 — *scientific* (arms now on
identical rows; raw arm sourced from the choke-point; float32 result). Phase 2 — *infrastructure only*.
Phase 3 — *scientific* (any statistic changed). Phase 4 — *infrastructure only*. Phase 5 — *scientific*
(permutation unit, pooling rules, attainable-α refusal).
