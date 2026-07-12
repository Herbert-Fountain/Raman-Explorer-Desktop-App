# Raman Explorer Desktop App

Desktop application for exploring single-cell **WITEC Raman area scans** alongside
separately-acquired **fluorescence images**, with registration, segmentation, and
band-overlay visualization (built on [napari](https://napari.org/)).

## Repository scope

This repository backs up the **application source code only**. Raw scientific data,
generated outputs, reports, and logs are **not** tracked here (see
[`.gitignore`](.gitignore)) — they are large binary/data files backed up separately.

To run the app, place the corresponding data directories (`data/`,
`Single Cell Area Scan .../`) alongside the code locally.

## Research notebook

[`RESEARCH_NOTEBOOK.md`](RESEARCH_NOTEBOOK.md) is a dated log of significant
changes — what changed, why, and the methodological decisions behind anything
that touches the scientific data. Kept as a durable record for writing up methods.

## Layout

| Path | Contents |
|------|----------|
| `src/` | Application modules and tests |
| `configs/` | Configuration files |
| `docs/` | Documentation |
| `RESEARCH_NOTEBOOK.md` | Dated change log / lab notebook |
| `Launch Raman Explorer.bat` / `.vbs` | App launchers (Windows) |
| `Install Desktop Shortcut.bat` | Creates a desktop shortcut |
| `raman_icon.ico` | Application icon |

## Key modules (`src/`)

- `napari_explorer.py` — app entry point; builds the napari viewer + the menu-bar modes
- `targeting_window.py` + `targeting_{segmentation,acquisition,registration,gating,display,session}.py`
  + `targeting_common.py` — the Targeting Setup controller, split into subsystem mixins (E14)
- `explore_window.py` — Explore mode (per-cell spectra inspection + FL gating)
- `analysis_panel.py`, `ask_panel.py`, `group_stats_panel.py`, `heatmap_panel.py`, `clustering_panel.py`,
  `help_panel.py` — the Results/Analysis tab panels (extracted from `main()`, E13-B)
- `raman_dataset.py`, `analysis_ingest.py`, `app_state.py` — the analysis data model + application state
- `raman_io.py`, `preprocess.py` — Raman-map loading & the fit/transform preprocessing pipeline
- `group_stats.py`, `correlation.py` — the per-wavenumber permutation-test statistics
- `registration.py`, `register_landmarks.py`, `landmark_fit.py` — image/scan registration
- `segmentation.py`, `segment_mosaic.py`, `cell_extraction.py`, `nucleus_seg.py` — cell/nucleus segmentation
- `session_io.py`, `session_incremental.py` — session save/load (`.zip` bundle; zarr migration planned, see
  `docs/ZARR_MIGRATION.md`)
- `stitch_montage.py`, `targeting.py`, `targeted_acquisition.py` — montage stitching & targeting geometry
- Standalone dev/analysis scripts live in `tools/` (`ingest.py`, `overlay.py`, `render_bands.py`,
  `diag_seam.py`, `inspect_session.py`, …)
