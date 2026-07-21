# Guided analysis — named groups + an "Ask" tab — Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-05
**Status:** Design approved (Herb, 2026-07-05); ready to plan.
**Scope:** Make the Results statistics self-explanatory: (1) any cell grouping carries a
user-given **name** (live/dead/…), used everywhere; (2) a new **Ask** tab lets the user
state a plain-language question and auto-runs the right test — a **compare-two-groups**
template (reusing the existing co-primary permutation test) and a **correlate-with-a-
continuous-variable** template (a new Spearman-ρ + permutation test).

## Motivation

The Group Stats tab drops the user into "A (ref) vs B" abstractions and hand-wiring of
groups/axes/corrections. Herb wants to (a) name groups at the source and see those names
throughout, and (b) be guided to phrase a question ("as [fluorescence] increases, how
does the Raman spectrum change?") and have the app pick + run the correct test.

## Non-goals (this spec)

- Cluster-derived groups feeding the pipeline (later; the named-group model leaves room).
- Multi-variable / partial correlation, regression modelling, or effect-size estimation.
- Changing the underlying permutation-test statistics of the group comparison (unchanged).

---

## 1. Named groups (foundation)

A **group** is a named set of cells: the app already keeps `_groups: {cell_id: label}` in
the Explore panel. Today labels are the fixed strings `"A"`/`"B"`; this generalizes them to
**user-chosen names**, and unifies the sources that produce them:

- **FL threshold gate.** The negative/positive name fields that already exist become the
  group names (e.g. type `live` for ≤-line, `dead` for >-line). On finalize, the gate
  writes `_groups = {cell_id: <that name>}` for the gated-in cells (in addition to the
  existing `_state['fl']['gates']` config used by the export pipeline).
- **Raman scatter polygon gate.** The current "Set Group A" / "Set Group B" buttons become
  a single **"Name this group…"** action (a small text field + button) that assigns the
  currently-gated cells the typed name in `_groups`. "Reset groups" and "Clear selection"
  stay.
- (Clusters — out of scope; would assign `cluster N` names the same way.)

**Where names show:** the BF cell fills (group color + name in the legend/status), the
Group Stats "Group by" selector (already supports gate labels — extend the A/B path to use
`_groups` names), and the new Ask tab.

**Data contract:** `_groups` is `{int cell_id: str name}` exposed via `_explore_ops`
(`get_groups`) as it is now. Any number of distinct names is allowed; the compare template
picks exactly two of them.

**Backward compatibility:** loading a session whose groups were `"A"`/`"B"` keeps working
(they are just names). The gate-label path in Group Stats is unchanged.

---

## 2. The "Ask" tab

A new tab, inserted **first** in `_make_analysis_panel`'s tab set (before Clustering /
Heatmap / Group Stats), built by a new `_build_ask_widget(ctx)` that follows the same
`ctx` contract as the other builders (`get_data`, `wavenumbers`, `get_groups`,
`gate_group`, `get_art`, session save hook). It has:

1. **Your groups** strip: chips listing the current named groups with cell counts; a
   rename field. Reads/writes `_groups` via `_explore_ops`.
2. **Question** row with a template selector (Compare / Correlate) that swaps the sentence:
   - **Compare:** `Do [group ▾] and [group ▾] differ in their Raman spectra?`
     - The two dropdowns list the named groups; must be two different names.
     - **Run** → the existing co-primary permutation test (`group_stats.permutation_test`
       on preprocessed + on raw, restricted to the shared wavenumber window), rendered as
       the same stacked mean±std + Δ-preprocessed + Δ-raw plots, but titled/legended with
       the two names. Status: `<name A> vs <name B>: Preprocessed N sig · Raw M sig · agree
       on K`.
   - **Correlate:** `As [variable ▾] [increases ▾], how does the Raman spectrum change?`
     - `variable` ∈ { each FL channel intensity (e.g. Live/Dead), Cell Area, Band A mean,
       Band B mean }. Values come from the same per-cell quantities the scatter axes use
       (`art['fl'][ch]`, `art['area']`, `_band_means()`), aligned to `art['ids']`.
     - `direction` ∈ { increases, decreases, changes either way }.
     - **Run** → the new correlation test (§3), rendered as a **correlation spectrum** (ρ
       vs wavenumber) for preprocessed and raw (co-primary), with significant wavenumbers
       marked. Status: `<var> vs Raman (<dir>): Preprocessed N sig · Raw M sig · agree K`.
3. **Save result → session** (mirrors Group Stats): persists the question, its named
   inputs, the ρ/Δ arrays, significance masks, params, and a provenance stamp (test
   description + git commit + timestamp) into `_state['ask_results']` (a list), bundled
   into the session like `group_stats_result`.

The Ask tab reuses the plotting helpers factored out of Group Stats (`_draw_diff`,
mean±std drawing) plus a new correlation-spectrum draw. Clustering / Heatmap / Group Stats
remain as the manual/advanced tools.

**No-data behavior:** the no-Raman placeholder guard in `_make_analysis_panel` already
covers the whole panel; within the tab, Run is disabled with a hint until ≥2 named groups
exist (compare) or a variable has ≥3 finite values (correlate).

---

## 3. Correlation test — new pure module `src/correlation.py`

Pure numpy, unit-tested, no Qt — the exact analog of `group_stats.py`.

**Statistic.** Spearman's ρ per wavenumber between a continuous variable `x` (shape
`(n_cells,)`) and the per-cell Raman intensity at each wavenumber (`spectra`, shape
`(n_cells, n_wn)`). Implemented by rank-transforming `x` once and rank-transforming each
wavenumber column once, then computing the Pearson correlation of ranks per column
(vectorized). Ties → average ranks.

**Inference is 100% permutation-based** (no analytic Spearman / t / Fisher-z p): the null
breaks the x↔spectrum pairing by permuting the cell order of `x`'s ranks (without
replacement) and recomputing all per-wavenumber ρ, `n_perm` times.

**Direction → tail:**
- `either`  → two-tailed: `p = (#{|ρ_perm| ≥ |ρ_obs|} + 1)/(N+1)`.
- `increase` → one-tailed positive: `p = (#{ρ_perm ≥ ρ_obs} + 1)/(N+1)`; a wavenumber can
  only be significant where `ρ_obs > 0`.
- `decrease` → one-tailed negative: `p = (#{ρ_perm ≤ ρ_obs} + 1)/(N+1)`; only where
  `ρ_obs < 0`.

**Dependence-safe multiple comparisons** from the SAME permutation null (as in
`group_stats`, so L2's ∑x²=1 negative dependence can't break BH):
- **max-statistic FWER.** Per permutation record the extreme of the signed/absolute ρ
  matching the tail: `either` → `max_w |ρ_perm|`; `increase` → `max_w ρ_perm`; `decrease`
  → `max_w (−ρ_perm)`. A wavenumber is significant if its matching statistic exceeds the
  `(1−alpha)` quantile of that max-null.
- **permutation-FDR.** Expected null exceedances vs observed at each candidate threshold,
  identical to `group_stats`.

**API:**
```python
def spearman_perm(spectra, x, direction="either", n_perm=10000, alpha=0.05,
                  seed=0) -> CorrResult
# CorrResult: rho (n_wn,), p_raw (n_wn,), fwer_sig (n_wn,) bool, fwer_threshold,
#             fdr_sig (n_wn,) bool, n, n_perm, alpha, direction
```
Deterministic given `seed`. Requires ≥3 cells with finite `x` and finite spectra (rows with
non-finite `x` or any non-finite spectral value are dropped, consistently, before ranking;
count of dropped rows reported).

**Co-primary raw + preprocessed** exactly like the group test: the Ask tab runs
`spearman_perm` on the preprocessed `spectra` (art) and on the raw band-results spectra
restricted to the preprocessed wavenumber window, and draws both correlation spectra.

---

## 4. Architecture / data flow

- `correlation.py` (pure, tested) — new.
- `group_stats.py` — unchanged (compare reuses `permutation_test`/`sensitivity`).
- `napari_explorer.py`:
  - group naming: FL-gate finalize + the renamed scatter-gate "Name this group…" write
    `_groups`; `_make_analysis_panel` gains `_build_ask_widget(ctx)` as the first tab.
  - `_build_ask_widget` reads `ctx.get_data()` (preprocessed spectra + ids),
    `ctx.wavenumbers`, `get_groups`, and — for raw + the continuous variables —
    `_targeting_shared['state']['band_results']`, `art['fl']`, `art['area']`,
    `_band_means()` via `_explore_ops`.
  - factor the difference-spectrum / mean±std drawing out of Group Stats into shared
    helpers the Ask tab reuses; add a correlation-spectrum draw.
  - session: `_state['ask_results']` saved into the display manifest (JSON-friendly) and
    restored, alongside the existing `group_stats_result`.

## 5. Phasing

- **Phase 1 — named groups + Compare template.** Generalize `_groups` naming (FL gate +
  scatter "Name this group…"), surface names in Group Stats + BF fills, add the Ask tab
  with the Compare template driving the existing co-primary permutation test. No new
  statistics. Delivers the readability win end-to-end.
- **Phase 2 — Correlate template + `correlation.py`.** Add the pure correlation module
  (unit-tested), the continuous-variable picker, the direction selector, and the
  correlation-spectrum rendering; wire session save/restore for correlation results.

Each phase is independently useful and shippable.

## 6. Testing

- `src/test_correlation.py` (pure): ρ matches `scipy.stats.spearmanr` on a fixture;
  permutation p is 1.0 for zero-signal data and small for a strong monotone relationship;
  one-tailed `increase`/`decrease` only flag the correct sign; NaN/absent-`x` rows dropped
  consistently; length-mismatch guard; determinism given seed; max-stat FWER threshold is
  the correct null quantile.
- Group naming: extend `test_pointlist_results` / a small pure helper if the name→group
  mapping is factored out; otherwise GUI-verified.
- GUI (`_build_ask_widget`, naming, rendering): `py_compile` + offscreen widget smoke
  where feasible + adversarial review, consistent with the rest of the app.

## 7. Risks

1. A wrong cell↔variable alignment would silently invert a correlation → the join is by
   cell id (same pattern as the FL axis + co-primary raw join, already reviewed), and unit
   tests pin the ρ values.
2. Direction/tail confusion → explicit one-tailed vs two-tailed spec above + tests that a
   known positive relationship is significant under `increase` but not `decrease`.
3. Scope creep in the Ask UI → keep it to the two templates + named groups; clusters and
   multi-variable are out.
