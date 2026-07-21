# Results: a "What this means" interpretation box — Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-05
**Status:** Design approved (Herb, 2026-07-05): facts + neutral guidance (no "confound"
labelling); a collapsible box under the plots. Covers Ask (Compare + Correlate) and Group
Stats (incl. the sensitivity test).
**Scope:** Add a plain-language "What this means" panel that explains the raw-vs-
preprocessed relationship and (for Group Stats) the sensitivity/robustness result — so a
non-statistician can read the outcome without external help.

## Motivation

The three plots + a terse status ("370 sig · Raw 668 sig") don't tell the user what the
raw-vs-preprocessed difference *means* (e.g. a smooth, broadly-significant raw ρ vs a
band-specific preprocessed ρ), and the sensitivity test's output isn't interpreted at all.
This adds a short, factual explanation the user can expand.

## Design

### 1. Pure helpers (extend `src/ask_summary.py`, unit-tested)

```python
def raw_vs_preprocessed(n_pre, n_raw, n_agree, n_total) -> dict
    # {"n_pre","n_raw","n_agree","n_total","raw_fraction","pre_fraction",
    #  "raw_broad"}  where raw_broad = raw_fraction >= 0.5 and n_raw > n_pre
    #  (raw significant across most of the window AND broader than preprocessed →
    #   an overall-amplitude pattern rather than band-specific).
def robustness(n_agree, n_pre, n_variants) -> dict
    # {"n_agree","n_pre","n_variants","frac","label"} where
    #  frac = n_agree/max(1,n_pre); label = "robust" (frac>=0.5), "partly robust"
    #  (0<frac<0.5), or "not robust" (frac==0).
```

Existing `compare_highlights`/`correlate_highlights` supply the single biggest effect.

### 2. The box (Ask: Compare + Correlate)

A **checkable `QGroupBox` "What this means"** (default expanded; unchecking collapses its
content) placed UNDER the three plots. A word-wrapped `QLabel` inside, filled on each Run.

**Compare content (facts + neutral guidance):**
> Comparing the mean spectra of **<A>** and **<B>**.
> • **Preprocessed** (baseline removed, then L2-normalized → *shape / composition*,
>   independent of overall brightness): **<n_pre>** wavenumbers differ significantly.
> • **Raw** (amplitude *and* shape): **<n_raw>**. **<n_agree>** agree.
> [if raw_broad] The raw difference is broad — an overall-amplitude difference (total
> signal), not band-specific; the preprocessed result isolates the compositional bands.
> Largest preprocessed change: **~<wn> cm⁻¹** (<A>→<B> the signal <rises/falls>, p<…>).

**Correlate content:**
> Correlating **<var>** with the Raman intensity at each wavenumber.
> • **Preprocessed** (shape): **<n_pre>** bands correlate significantly.
> • **Raw** (amplitude): **<n_raw>**.
> [if raw_broad] Raw is broadly correlated across the window — an overall-amplitude
> effect (brighter cells); preprocessed isolates which *bands* track <var>. Trust the
> preprocessed bands for composition.
> Strongest preprocessed correlation: **~<wn> cm⁻¹** (ρ=<ρ>, <positively/negatively>).

Neutral by design: it says raw carries *amplitude* and preprocessed carries *composition*,
and which to use for composition — it does NOT call the raw pattern an "artifact" or
"confound" (a case-by-case judgment).

### 3. The box (Group Stats) + sensitivity interpretation

Group Stats gets the same "What this means" box. Its Compare paragraph mirrors §2. When the
**Sensitivity** checkbox was run, append a robustness sentence from `robustness(...)` over
the sensitivity result (`{"variants": {name: PermResult}, "agreement": bool[]}`):

> **Robustness:** <n_agree> of <n_pre> significant bands stay significant under **all
> <n_variants>** preprocessing variants — *<robust | partly robust | not robust>*. [if not
> robust] The finding depends on the preprocessing choice; interpret cautiously. [if
> robust] The finding is stable regardless of preprocessing.

Per-variant counts (`name: n_sig`) are listed compactly for transparency.

### 4. Data flow

Both widgets already compute the preprocessed + raw `PermResult`/`CorrResult` and (Group
Stats) the sensitivity dict. The box's fill function reads those, calls the pure helpers,
and formats the paragraph. No new computation, no new statistics.

## Non-goals

- No molecular / band-name assignment (would fabricate domain knowledge).
- No new statistics; no change to the permutation / Spearman tests or the sensitivity
  computation.
- No claim that the raw pattern is an artifact/confound — amplitude-vs-composition framing
  only.

## Testing

- `test_ask_summary.py` (extend): `raw_vs_preprocessed` sets `raw_broad` correctly at the
  boundary (≥0.5 fraction AND n_raw>n_pre; false otherwise); `robustness` labels
  robust/partly/not at the frac thresholds and never divides by zero when n_pre==0.
- GUI (box render, collapse, sensitivity sentence): `py_compile` + offscreen import +
  adversarial review; manual — Run → the box explains raw vs preprocessed; run Sensitivity
  → the robustness sentence appears; collapse/expand works.
