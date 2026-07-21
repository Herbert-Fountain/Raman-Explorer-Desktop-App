# Ask tab: self-explanatory results — Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-05
**Status:** Design approved (Herb, 2026-07-05): loading indicator; auto plain-language
header framed as an A→B transition; group-named axes; a wavenumber-window note.
**Scope:** Make the Ask tab's Compare (and Correlate) results legible without prior
stats knowledge: a clear "running" indicator, an auto-generated plain-language summary,
axis labels that use the group names, and a note explaining the analysed wavenumber
window. Small graph-spacing tidy-up.

## Motivation

The Compare result renders three plots + a terse status ("Dead vs Live: Preprocessed 62
sig · Raw 0 sig"). A user who isn't a stats specialist can't tell (a) that anything
happened when Run is pressed, (b) what the plots *mean*, or (c) why the x-axis stops at
~3100 cm⁻¹ (≈600 points, not "all" wavenumbers). This adds plain-language scaffolding.

## Current state

`_build_ask_widget._ask_run_compare` (and `_ask_run_correlate`) already set a "Running N
permutations over M wavenumbers…" status + `processEvents()` before the compute, then
draw `mean_plot` / `diff_plot` / `raw_diff_plot` and a status line. Labels are fixed
("Δ preprocessed = B − A"). The result (`group_stats.PermResult`) exposes `delta`,
`p_raw`, `fwer_sig`/`fdr_sig`, `fwer_threshold`, `n_a`, `n_b`; the wavenumber axis `wn_a`
is the preprocessed window and `X.shape[1]` its length. Correlate's result
(`correlation.CorrResult`) exposes `rho`, `p_raw`, `fwer_sig`/`fdr_sig`, `n`.

## Design

### 1. Loading indicator

Around the (main-thread) compute in both run functions: set a **wait cursor**
(`QApplication.setOverrideCursor(Qt.WaitCursor)`) and change the Run button text to
"Running…", restoring both in a `finally`. The existing status line stays. The wait
cursor is the unmistakable "it's working" cue; `processEvents()` paints it before the
blocking fit.

### 2. Auto plain-language header (pure helper + UI format)

New pure helper `src/ask_summary.py` (numpy, unit-tested) turning a result into the KEY
facts, so the wording is tested away from Qt:

```python
def compare_highlights(delta, sig, wn, p_raw) -> dict | None
    # among significant wavenumbers, the one with the largest |delta|; returns
    # {"n_sig", "wn", "delta", "p", "rises"} (rises = delta>0), or None if n_sig==0.
def correlate_highlights(rho, sig, wn, p_raw) -> dict | None
    # among significant wavenumbers, the largest |rho|; {"n_sig","wn","rho","p","positive"}.
```

The Ask widget formats a header `QLabel` above the plots:

- **Compare (A→B transition framing, Herb's choice):**
  `From <A> to <B>: <n_sig> wavenumbers change significantly (<correction>, α=<α>). Largest
  change at ~<wn> cm⁻¹ — the signal <rises|falls> there (Δ=<delta>, p<threshold>).`
  If `n_sig == 0`: `From <A> to <B>: no wavenumbers reach significance (<correction>,
  α=<α>).`
  A **tooltip** on the header clarifies the statistic so the framing can't mislead a
  methods write-up: *"A between-group difference of the mean spectra (permutation test),
  not an observed time course."*
- **Correlate:** `As <var> <increases|decreases|changes>, the Raman signal changes most at
  ~<wn> cm⁻¹ (ρ=<rho>, p<…>); <n_sig> wavenumbers significant.`

Direction words come from the sign of `delta` (B−A) / `rho`, so "rises/falls" follows the
user's A/B pick. `p` is reported as `p<1/(N+1)` when the raw p hits the permutation floor,
else the rounded value. NO molecular/band-name assignment is generated (that would be
fabricated domain knowledge) — only wavenumber, direction, magnitude, and p.

### 3. Group-named axes

`diff_plot` left label → `Δ = <B> − <A> (×0.001)`; `raw_diff_plot` → `Δ raw = <B> − <A>`;
`mean_plot` keeps its per-group legend (already names A/B). Set on each run (names known
only then). Correlate keeps `ρ preprocessed` / `ρ raw`.

### 4. Wavenumber-window note

A small grey `QLabel` under the plots (both templates), set each run:
`Analysis: <wn.min>–<wn.max> cm⁻¹ (<len> points). Preprocessing crops to the informative
Raman window — the region near the laser line and beyond ~3100 cm⁻¹ carries little cell
signal and is dropped.`
This directly answers "why ~600 and not all wavenumbers".

### 5. Graph spacing

Add a few px of layout spacing between the three stacked plots (and header/note), so they
don't crowd. Purely cosmetic.

## Non-goals

- No molecular band assignment / peak naming (would fabricate domain knowledge).
- No threading of the permutation test (wait cursor suffices for a few-second compute).
- No change to the statistics, the co-primary design, or Group Stats (the advanced tab is
  left as-is; only the Ask tab is made self-explanatory here).

## Testing

- `src/test_ask_summary.py` (pure): `compare_highlights` picks the largest-|Δ| SIGNIFICANT
  wavenumber (not the global max), reports the correct direction sign and p, returns None
  when nothing is significant; `correlate_highlights` likewise for |ρ|.
- GUI (indicator, header/label/note rendering): `py_compile` + offscreen import +
  adversarial review; manual — press Run and see the wait cursor + header sentence + the
  window note; flip A/B and see the direction word flip.
