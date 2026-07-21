# Reference spectra — what real single-cell Raman data actually looks like

**Purpose: context, not storage.** This is a small, deliberately-chosen sample of real spectra so that a
future session (human or AI) can see the actual shape, scale and noise of this project's data without
loading a 1.5 GB session — and can build figures from real numbers instead of plausible-looking
invented ones.

> **Policy note.** `CLAUDE.md` states the repo tracks *source code only — raw data and generated outputs
> are not tracked*. **This directory is a deliberate, documented exception**, kept small on purpose. Do
> not treat it as a precedent for committing datasets, and do not delete it as a policy cleanup.

## Files

| File | Shape | Wavenumber axis |
|---|---|---|
| `spectra_raw.csv` | 20 cells × 1024 | **−330.5 … 3806.3 cm⁻¹** (native detector) |
| `spectra_preprocessed.csv` | 20 cells × 668 | **374.0 … 3096.8 cm⁻¹** (cropped) |

Both are wide CSV. First three columns are `cell_id`, `group`, `fl_intensity`; **every remaining column
header is a wavenumber in cm⁻¹**, and the cell value is the intensity at that wavenumber.

### ⚠️ The two files are on DIFFERENT axes — do not align them by column index

Raw carries all 1024 native detector channels, including the region below ~370 cm⁻¹ that is cropped away
before analysis. Preprocessed carries the 668 channels that survive the crop. **Joining them positionally
gives silently wrong pairings.** Match on the wavenumber value in the header, or crop the raw file to
[370, 3100] first.

## What one row is

One row is **one cell**: the mean of the 1–5 Raman points acquired on that cell. It is not a single
laser spot.

- `cell_id` — the cell's id in the source session's segmentation.
- `group` — `live` or `dead`, assigned by thresholding the fluorescence channel at **22873.88**.
  The stain is **Thermo Fixable Blue**, which is UV-excited (~350 ex / 450 em). Excitation for Raman is
  always **532 nm**, so the stain is spectrally separate and does **not** contaminate the Raman signal.
- `fl_intensity` — that cell's fluorescence readout, the value the gate was applied to.

## Units and scale

Raw values are **detector counts** (order ~700–800 in the fingerprint region for this sample).
Preprocessed values are **unitless**: after baseline subtraction and L2 normalisation each spectrum is a
unit vector, so values are small and **negative values are normal and expected** — they are
baseline-subtracted residuals, not raw counts, and must not be clamped to zero.

## Preprocessing applied to `spectra_preprocessed.csv`

Produced by this repo's own `RamanPreprocessor` from `configs/config.yaml`, in this order:

```
despike     Whitaker-Hayes, threshold 7.0, window 4
crop        370–3100 cm⁻¹  (1024 → 668 channels)
baseline    arPLS (pybaselines), lam = 1e6
denoise     Savitzky-Golay, window 9, polyorder 3
normalize   L2
```

To reproduce: `preprocessor_from_config(load_config("configs/config.yaml")).fit_transform(raw, wavenumbers)`.

## How these 20 cells were chosen

- **10 `live` + 10 `dead`**, spread evenly across each group's fluorescence range (not clustered at the
  extremes), so the sample is representative rather than flattering.
- **Cosmic-ray-free only.** 56 of the 2,050 cells in the source session carry a cosmic spike — a
  single-channel artifact reaching 68–99% of the whole spectral range. Those were excluded so this sample
  shows *spectra*, not detector artifacts. Be aware such spikes exist in the real data; they are handled
  by point-level exclusion in the analysis path.
- Selection is deterministic (fixed ordering by fluorescence), so this file is reproducible.

## Provenance

- Source session: `Save_Session_21_Date_7_7_26.zip` (not in the repo — raw data stays out).
- Sample: Huh7 cells. The project also works with pHDFs, which are spindlier; this sample is Huh7 only.
- Extracted 2026-07-21 from the session's `band_results.npz` + `mosaic_cells.csv` + `fl_gates.json`.

## What this is good for — and what it is not

**Good for:** seeing real band structure (the CH-stretch near 2900–2950 cm⁻¹ dominates; the fingerprint
region below ~1800 cm⁻¹ is much weaker), understanding the scale difference between raw and preprocessed,
sanity-checking a plot, and **building figures from real data**.

**Not good for:** statistics or conclusions. Twenty hand-picked, spike-free cells from one well on one day
is not a dataset — it is an illustration. Any real analysis runs over the full session through the app's
own ingest path, which applies exclusions, provenance and QC this file does not carry.
