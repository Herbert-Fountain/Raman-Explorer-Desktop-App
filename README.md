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
| `diag_seam.py` | Stitching/seam diagnostic script |
| `Launch Raman Explorer.bat` / `.vbs` | App launchers (Windows) |
| `Install Desktop Shortcut.bat` | Creates a desktop shortcut |
| `raman_icon.ico` | Application icon |

## Key modules (`src/`)

- `cell_explorer.py`, `napari_explorer.py` — interactive viewers
- `ingest.py`, `raman_io.py`, `preprocess.py` — data loading & preprocessing
- `registration.py`, `register_landmarks.py`, `landmark_fit.py` — image/scan registration
- `segmentation.py`, `segment_mosaic.py`, `cell_extraction.py` — cell segmentation
- `overlay.py`, `render_bands.py`, `bands.py` — Raman-band overlay rendering
- `stitch_montage.py`, `targeting.py`, `targeted_acquisition.py` — montage stitching & targeting
