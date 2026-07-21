# Group Stats — permutation testing of live-vs-dead spectra — Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-05
**Status:** Design approved (Herb, 2026-07-05); ready to plan.
**Scope:** A Results tab that compares two groups of per-cell spectra with a
per-wavenumber permutation test + multiple-comparison correction + a
preprocessing-sensitivity analysis. Builds on the band-results→`art` foundation.

## Motivation

Characterize which Raman bands differ between the acquisition FL-gate groups (e.g.
live vs dead). Requires an assumption-free hypothesis test (the group distributions
are unknown) with honest multiple-comparison control and a demonstration that the
result is not an artifact of the preprocessing pipeline.

## Decisions

| Decision | Choice |
|---|---|
| Test | Two-tailed permutation test per wavenumber; statistic `delta = mean(B) − mean(A)`; empirical null by shuffling A/B labels **without replacement** (same group sizes), N permutations; `p = (#{|perm|≥|obs|}+1)/(N+1)`. No PDF assumption. (Cohen, *Modern Statistics* 2024, Ch. 16.) |
| Data tested | The **preprocessed** per-cell spectra that are displayed — NOT raw. (Rationale: the Live/Dead stain fluorescence is a baseline confound; banded acquisition varies intensity by Z. Test + display the same quantity. Preprocessing is per-spectrum → no group leakage → permutation valid.) |
| Corrections | From ONE permutation null: raw p; **max-statistic FWER** (extreme-value); **permutation-FDR**. Both corrections dependence-agnostic → valid under L2 (plain BH's PRDS is broken by L2's `∑x²=1`). User picks which to view. |
| Grouping | User-selectable: acquisition FL gate (`art["gate_group"]`) or manual A/B (`ctx.group_a/group_b`); reference-group (= A) pick. |
| Sensitivity | Re-run under K preprocessing variants (baseline-only, baseline+L2, baseline+area-norm); report agreement (which wavenumbers significant across ALL variants). Built + unit-tested. |
| Structure | Pure tested `src/group_stats.py`; thin napari widget, background-threaded run + progress. |

## Architecture

### Pure module `src/group_stats.py` (unit-tested)

```python
@dataclass
class PermResult:
    delta: np.ndarray            # (n_wn,) observed mean(B)-mean(A)
    p_raw: np.ndarray            # (n_wn,) two-tailed empirical p
    fwer_sig: np.ndarray         # (n_wn,) bool: passes max-statistic FWER @ alpha
    fwer_threshold: float        # |delta| threshold from the max-null
    fdr_sig: np.ndarray          # (n_wn,) bool: passes permutation-FDR @ alpha
    n_a: int; n_b: int; n_perm: int

def permutation_test(spectra, mask_b, n_perm=10000, alpha=0.05, seed=0) -> PermResult
    # spectra: (n_cells, n_wn) PREPROCESSED per-cell; mask_b: (n_cells,) bool (True=B, else A).
    # Builds the per-wavenumber null AND the max-|delta| null in one pass (vectorised
    # over wavenumbers per permutation). Deterministic given seed.

def sensitivity(raw_spectra, wn, mask_b, variants, n_perm=10000, alpha=0.05, seed=0)
    # variants: list of (name, preprocessor_factory). For each: preprocess raw → run
    # permutation_test → collect fwer_sig / fdr_sig. Returns per-variant PermResult +
    # an `agreement` mask (significant under ALL variants) for the chosen correction.
```

Key implementation points (for tests + review):
- **Two-tailed via absolute value** against the observed `|delta|`.
- **Without replacement** = `rng.permutation` of the label vector (a relabeling),
  preserving group sizes — NOT bootstrap.
- **max-statistic**: per permutation record `max_w |delta_perm(w)|`; FWER threshold =
  the `(1−alpha)` quantile of that max-null; `fwer_sig = |delta| > threshold`. This
  uses the joint permutation distribution → dependence-agnostic.
- **permutation-FDR**: for a grid of thresholds, expected #false-positives from the
  null vs observed #rejections → FDR estimate; pick the threshold giving FDR ≤ alpha.
  (Standard permutation-FDR; dependence-agnostic.)
- Deterministic (seeded `np.random.default_rng`) so tests + reruns reproduce.

### napari widget `_build_group_stats_widget(ctx)` (thin glue)

- Hook: `tabs.addTab(_build_group_stats_widget(ctx), "Group Stats")` at
  `napari_explorer.py:3384`, inside `_make_analysis_panel`. **Must handle `ctx=None`**
  (legacy Analysis dock) exactly like `_build_heatmap_widget`.
- Controls: grouping combo (FL gate / A/B); reference-group + other-group combos
  (populated from the gate labels or A/B); correction combo (raw / FWER / FDR);
  N-permutations + alpha; "Run" button; a "Sensitivity" checkbox.
- Data: `get_data = _get_analysis_data if ctx is None else ctx.get_data` → per-cell
  preprocessed spectra + ids; `wn = ctx.wavenumbers`; grouping from a NEW
  `ctx.gate_group` (exposed via `_explore_ops["get_gate_group"]`) or A/B sets.
  Raw per-cell spectra (for sensitivity) from `_state["band_results"].spectra`.
- Compute OFF the UI thread (worker thread + progress, like the band-compute
  loading) since N×n_wn permutations take seconds; results marshalled back to draw.
- Display: pyqtgraph — (top) overlaid group **mean ± std** spectra; (bottom) the
  **difference spectrum** `delta(w)` with significant wavenumbers highlighted
  (per the chosen correction); a readout of n per group, N, alpha, # significant,
  and (sensitivity on) # significant under ALL variants.

### Plumbing additions

- `_explore_ops["get_gate_group"] = lambda: art.get("gate_group")`; add `gate_group`
  to the `_ctx` SimpleNamespace so Results can read it.
- No change to `art["spectra"]`; no change to existing tabs.

## Methodological notes (for the notebook)

1. **Test on preprocessed, not raw** — the stain fluorescence is a baseline confound
   and banded acquisition varies intensity by Z, so raw testing would be dominated by
   confounds; test + display the same per-spectrum-preprocessed quantity.
2. **Permutation validity under preprocessing** — preprocessing is per-spectrum
   (blind to group), so labels stay exchangeable under H₀; the permutation p-values
   are exact regardless of the normalization used.
3. **Dependence-safe correction under L2** — L2's `∑x²=1` induces negative dependence,
   breaking BH-FDR's PRDS; the max-statistic FWER and permutation-FDR use the joint
   permutation null and need no dependence assumption.
4. **Sensitivity analysis** — conclusions reported as robust only where significance
   holds across preprocessing variants; this, not a raw test, is the guard against
   preprocessing-driven artifacts.

## Non-goals (YAGNI)

- No cluster-based correction yet (max-stat + FDR first; cluster is a future add).
- No cross-group ML (that's the ML tab).
- No new persistence of results beyond the existing snapshot (results recompute).

## Testing

- `src/test_group_stats.py` (pytest): permutation_test on a synthetic dataset with a
  planted difference at known wavenumbers (low p there, ~uniform elsewhere);
  two-tailed symmetry; determinism (same seed → same p); max-stat FWER threshold ≥
  per-wavenumber for correlated data; FDR monotonicity; sensitivity `agreement` =
  intersection across variants; degenerate cases (a group with <2 cells → clean
  error/empty).
- napari glue: `py_compile` + offscreen widget smoke; manual (Results → Group Stats).

## Integration risks

1. `_build_group_stats_widget` MUST branch on `ctx is None` (legacy Analysis).
2. Long compute must be off the UI thread (freeze otherwise).
3. Raw spectra for sensitivity available only in band-results mode (from
   `_state["band_results"]`); disable sensitivity gracefully in legacy/area-scan mode.
