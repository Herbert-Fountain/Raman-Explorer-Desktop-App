# Explore: blank-based background subtraction + session counters — Design

> *Note: file paths below predate the `src/raman/` package migration (2026-07-13) — `src/<module>.py` is now `src/raman/<pkg>/<module>.py`.*

**Date:** 2026-07-05
**Status:** Design approved (Herb, 2026-07-05): whole-analysis scope; counter = cell
spectra only; the co-primary "raw" is also blank-subtracted.
**Scope:** Add an Explore toggle that subtracts a measured background (the mean of the
collected blank spectra) from every cell's spectrum before preprocessing — affecting the
whole analysis — plus a live readout of cells imaged and cell spectra collected this
session.

## Motivation

The preprocessor applies a *mathematical* baseline (fit), but the acquisition also carries
a *measured* background (substrate / media / instrument) captured by the blank points that
are collected alongside the cells. Subtracting the measured blank removes that real
background directly. Herb wants a one-click toggle to apply it across the whole analysis,
and a running count of how much has been measured this session.

## Current state (relevant code)

- **Blanks are retained.** `pointlist_results.MergedResult.point_spectra` is
  `(kind, cell_id) -> {sub_point: raw spectrum}` and keeps `("blank", i)` points; both
  cells and blanks are raw CCD counts. `n_blanks` counts them.
- **Per-cell art is preprocessed.** `analysis_ingest.build_art_from_merged(cell_ids, wn,
  spectra, point_spectra, groups, labels, um_per_px, preprocessor)` applies the
  preprocessor (baseline → SG → L2) to the raw per-cell means → `art["spectra"]`. The
  viewer shows `art["spectra"][i]`.
- **Co-primary "raw"** in Group Stats / Ask reads `st["band_results"].spectra` (raw)
  directly and crops it to the preprocessed wavenumber window.
- **Threaded build.** `_build_from_band_results()` runs the ingest on a worker thread; its
  signature is the `band_results_token`; `_maybe_autobuild` rebuilds when the token
  changes; `_results_token()` (Results reuse) and the embedding fingerprint derive from the
  spectra/token.
- **Counts.** `band_results.cell_ids` (cells) and `band_results.point_spectra` (per-point,
  with kinds) are the ground truth; `_state["measured_ids"]` accumulates across bands.

## Design

### 1. Pure helper — `src/background.py` (numpy, unit-tested)

```python
def mean_blank_spectrum(point_spectra) -> np.ndarray | None
    # Mean over EVERY blank sub-point spectrum ( ("blank", i) keys ). None if no blanks.
def subtract_background(spectra, background) -> np.ndarray
    # spectra - background (broadcast over rows); no-op passthrough if background is None.
```

Pinned by tests: mean over all blank sub-points; None when no blanks; subtraction is exact
and shape-safe; a wavenumber-length mismatch is rejected (never silently mis-subtracts).

### 2. `build_art_from_merged(..., background=None)`

New optional `background` (a wavenumber-length vector). When provided, each raw per-cell
mean AND each retained per-point spectrum has `background` subtracted **before** the
preprocessor runs. `background=None` is exactly today's behavior.

### 3. The toggle + counters (Explore right panel)

Right of the "Show spectral viewer" checkbox:

- **`Subtract background (blanks)` checkbox.**
  - On toggle: if turning ON and there are **no blanks**, revert to off and show the
    message *"No blanks collected yet — acquire blank points to enable background
    subtraction."* (status line, non-fatal).
  - Otherwise set `_state["subtract_background"]` and force a rebuild:
    `_build_from_band_results()` runs (threaded, busy dialog) with
    `background = mean_blank_spectrum(res.point_spectra)` when ON, else `None`. This
    re-processes `art` and flows into the viewer, heatmap, Group Stats, Ask, and the
    (auto-recomputed) embeddings.
- **Counters label**, live: `Cells imaged: {N} · Cell spectra: {M}`
  - `N` = number of distinct measured cells = `band_results.cell_ids.size`.
  - `M` = total **cell** point-spectra = `Σ len(subs) for (kind,cid),subs in
    band_results.point_spectra.items() if kind == "cell"` (blanks excluded, per Herb).
  - Refreshed whenever band results change (band load / rebuild) and on Explore entry.

### 4. Whole-analysis wiring (the build signature)

Toggling background subtraction changes the spectra but NOT the `band_results_token`, so
the build signature must incorporate it or the reuse/autobuild caches would serve stale
data:

- **Single source of truth:** `_build_from_band_results` itself reads the flag —
  `background = mean_blank_spectrum(res.point_spectra) if _state.get(
  "subtract_background") else None` — so *every* build path (the toggle, autobuild on
  Explore entry, and session restore) is consistent. It also stashes that vector in
  `_state["background_spectrum"]` for the co-primary raw path.
- `_build_from_band_results` sets `art["built_from"] = f"{band_results_token}|bg={int(on)}"`.
- `_maybe_autobuild` compares against the same composite, so entering Explore/Results after
  a toggle rebuilds. `_results_token()` already reads `art["built_from"]`, so Results
  rebuilds too. The embedding fingerprint is content-based (values change) → embeddings
  auto-recompute. All consistent, no stale caches.
- `_state["background_spectrum"]` holds the current mean-blank vector (or None) so the
  **co-primary raw** path can read it.

### 5. Co-primary "raw" also subtracts (Herb's call)

Group Stats `_run` and Ask `_ask_run_compare` / `_ask_run_correlate` crop
`band_results.spectra` (raw) to the preprocessed window. When
`_state["background_spectrum"]` is set, they subtract the (identically cropped) background
from that raw crop before the permutation / Spearman test — so "raw" and "preprocessed"
both reflect the subtraction and stay consistent.

### 6. Persistence

`_state["subtract_background"]` is saved into the session display manifest and restored on
load (the mean blank is recomputed deterministically from the restored band results, so it
is not itself stored). On restore, the build applies it.

## Methodological decisions (affect the quantitative data — for the notebook)

- **What is subtracted:** the mean of *all* blank sub-point spectra collected so far, in
  raw CCD counts, subtracted per-wavenumber from each cell's raw spectrum **before** the
  mathematical baseline / SG / L2 preprocessing. It is a measured-background removal,
  complementary to (not a replacement for) the baseline fit.
- **Scope:** whole analysis — viewer, heatmap, Group Stats, Ask, embeddings — and the
  co-primary "raw" is subtracted too, so raw and preprocessed are consistent.
- **Off by default;** a session records whether it was on. The notebook entry will state
  this so a figure's provenance is unambiguous.

## Non-goals

- No per-band or spatially-local blank models (single global mean blank).
- No blank outlier rejection / scaling factor (straight mean, straight subtraction).
- No change to the preprocessor itself or to the FL / targeting paths.

## Testing

- `src/test_background.py` (pure): `mean_blank_spectrum` averages all blank sub-points and
  returns None with no blanks; `subtract_background` is exact, broadcasts over rows, and
  raises on a wavenumber-length mismatch; a round-trip (subtract then add) restores input.
- `test_analysis_ingest`: extend to assert `build_art_from_merged(..., background=b)`
  equals subtracting `b` from the raw means then preprocessing (and `background=None` is
  unchanged).
- GUI (toggle, counters, no-blanks message, rebuild wiring): `py_compile` + offscreen
  import + adversarial review focused on the build-signature/stale-cache path and the raw
  co-primary subtraction alignment. Manual: toggle on with blanks → spectra shift and all
  tabs update; toggle with no blanks → message; counters track band loads; reload session
  → state restored.

## Phasing

1. `background.py` + tests; `build_art_from_merged(background=)` + tests.
2. Toggle + counters + no-blanks message + threaded rebuild + build-signature wiring.
3. Co-primary raw subtraction (Group Stats + Ask) + session persistence + notebook.
