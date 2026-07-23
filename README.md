# Raman Cell Explorer

A **napari** desktop application for single-cell **Raman microscopy with fluorescence**. It
registers a WITEC Raman area scan to separately-acquired fluorescence images, segments individual
cells, gates them by fluorescence intensity, plans and exports multi-point acquisition targets, and
runs publication-grade **per-wavenumber statistics** comparing user-defined cell groups.

Built for a doctoral project studying single-cell chemistry (e.g. live/dead viability) by joining a
cell's Raman spectrum to its morphology and fluorescence.

![Targeting Setup: a bright-field tissue image with a fluorescence overlay (cyan), segmented cells
(green/magenta), landmark registration (red hull), and the per-cell targeting controls](docs/images/overlay.png)

## What it does

A full pipeline from raw instrument data to statistics, in one app:

1. **Register** — load a WITEC Raman area scan + fluorescence image(s) and align them with a
   least-squares landmark fit (pixel ↔ calibrated stage coordinates).
2. **Segment** — detect cells (and optionally nuclei) with Cellpose; manually fix masks.
3. **Gate** — read per-cell fluorescence and gate cells on an interactive area × intensity dot plot
   (a sliding threshold or a polygon lasso) into named groups.
4. **Target** — place *N* Raman points per cell, band them by focal Z, and export a WITEC
   point-list CSV that steers the stage/laser; each point is labeled so the collected spectrum
   joins back to its cell.
5. **Analyze** — inspect per-cell spectra, cluster them, and run per-wavenumber group statistics.

![The Explore analysis view — per-cell dot plot with fluorescence gating](docs/images/analysis.png)

## The statistics core

The analysis is intentionally careful, and it's the part most worth reading
([`group_stats.py`](src/raman/analysis/group_stats.py), [`correlation.py`](src/raman/analysis/correlation.py) — both pure,
Qt-free, and unit-tested):

- **Exact permutation p-values** (Phipson–Smyth `(count+1)/(n_perm+1)`), never a normal
  approximation.
- **Dependence-safe multiple-comparison control** — a max-statistic FWER *and* a permutation-FDR
  built from the **same** null, chosen deliberately because L2 spectral normalization induces
  negative dependence that violates the Benjamini–Hochberg assumption.
- **Honest effect sizes** — Cohen's d / rank-biserial returned as `NaN` (not a fabricated 0) when
  undefined, with optional bootstrap confidence intervals drawn from an independent RNG so the null
  stays reproducible.
- **Reproducible** — seeded RNG and a provenance stamp (git commit + preprocessing params).

## Quickstart

You supply your own data (see *Repository scope* below); the app then runs from source:

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate      macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
python src/raman/app/napari_explorer.py --config configs/config.yaml
```

On Windows you can instead double-click **`Launch Raman Explorer.bat`**. Requires **Python 3.12+**;
Cellpose segmentation uses PyTorch (CPU works; a CUDA GPU is faster).

> Note: `pip install .` (or `pip install -e .`) installs the package and the `raman-explorer` console
> entry point — that works today. GPU users should install the CUDA build of PyTorch first (see
> `requirements.txt` / `scripts/setup-uv-env.ps1`); a bare `pip install` pulls the CPU wheel of torch.

## Repository scope

This repo tracks **application source code only**. Raw scientific data, generated outputs, sessions,
and logs are **not** tracked (see [`.gitignore`](.gitignore)) — they are large and backed up
separately. To run against real data, place your `data/` directories alongside the code locally.

## Layout

| Path | Contents |
|------|----------|
| `src/` | Application modules + their `test_*.py` unit tests |
| `configs/` | Configuration (`config.yaml`) |
| `docs/` | Documentation, roadmap, and design notes |
| `tools/` | Standalone dev/analysis scripts (`ingest.py`, `overlay.py`, `render_bands.py`, …) |
| [`RESEARCH_NOTEBOOK.md`](RESEARCH_NOTEBOOK.md) | Dated lab-notebook log for the methods write-up |
| `Launch Raman Explorer.bat` / `.vbs` | Windows launchers |

## Key modules (`src/`)

- **App shell** — `napari_explorer.py` (entry point + menu-bar modes); the mode controllers
  `targeting_window.py` (+ `targeting_{segmentation,acquisition,registration,gating,display,session}.py`),
  `explore_window.py`, `results_window.py`, and the Results/Analysis panels
  (`group_stats_panel.py`, `ask_panel.py`, `clustering_panel.py`, `heatmap_panel.py`, …).
- **Data model** — `raman_dataset.py`, `analysis_ingest.py`, `app_state.py`, `session_io.py`.
- **Science (pure, Qt-free, well-tested)** — `group_stats.py`, `correlation.py`, `preprocess.py`,
  `cell_sampling.py`, `fl_channels.py`, `focal_bands.py`, `registration.py`, `landmark_fit.py`,
  `segment_mosaic.py`, `nucleus_seg.py`.
- **Instrument** — `witec_driver.py`, `acquire_cli.py`, `targeted_acquisition.py` (WITEC COM SDK).

## Testing

The pure-analysis modules are unit-tested (`pytest src`, 1000+ tests). A **GUI golden harness**
(`RAMAN_GUI_GOLDEN=1 pytest src/test_gui_golden.py`) boots the real app with a session and renders
every window mode offscreen to compare against committed image + widget-tree goldens — so UI changes
are visually regression-tested. A `test_no_dangling_globals.py` guard and CI-tracked size metrics
keep the refactor honest.

## Status

Actively developed. The analysis core is stable and tested; the god-methods are decomposed and the
UI-controller layer is now finishing the decoupling (declaring the controller-object contracts), with
the scaling/data-model work in progress — see
[`docs/CODEBASE_HEALTH.md`](docs/CODEBASE_HEALTH.md) for the honest roadmap.
