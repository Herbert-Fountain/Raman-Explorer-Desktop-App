# Targeting fixtures — real WITec data (downsampled)

These two files are **real WITec output** from the acquisition that produced
`Save_Session_21` (band 09, focal offset z+38.5 µm), provided by Herb on 2026-07-10 to
unblock the acquisition-path verification gaps recorded in `docs/CODEBASE_HEALTH.md`.

They are a faithful **subset** of the originals, not synthetic data: 10 real cells were
kept (ids 739, 740, 746, 760, 763, 780, 783, 785, 787, 798) with all their points and
**all 1024 wavenumbers**, every value unchanged. Only whole cell-columns / point-rows
were dropped, to keep the committed fixture small (the full band export is 18 MB; this
subset is ~650 KB). The checklist item explicitly forbids *synthesizing* domain values —
a downsampled real subset preserves that: the spectra, the wavenumber axis and the stage
coordinates are exactly what the instrument wrote.

## Files

- **`band_09_result.csv`** — a WITec per-point spectra export (the "band-result export"
  read by `TargetingWindow._load_band_result`, and the "scan" whose header
  `_apply_scan_from_path` reads for measured-cell ids). Layout: an `X-Axis` column (nm)
  plus one column per acquired point, named `c{cell}_p{point}--Spectrum--{n}--Spec.Data 1`;
  row 1 is the header, row 2 the units, rows 3+ the 1024 spectral samples. The X-axis is in
  **nm**, so the reader converts it to Raman shift using the 532 nm laser.
- **`point_list_band_09.csv`** — the matching WITec point list (`point_list_path`): one row
  per point, `c{cell}_p{point}, stage_x_µm, stage_y_µm`.

## What they unblock

`test_band_fixture.py` exercises the real `read_pointlist_result` + `merge_band_results`
pipeline on this real data (previously only tiny synthetic arrays were tested). The same
files back the follow-up before/after proofs for `_load_band_result` and
`_apply_scan_from_path`, and a coverage-overlay golden — see the checklist.
