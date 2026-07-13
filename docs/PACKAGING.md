# Packaging & installation

## What exists today

- **`pyproject.toml`** is the project's declarative config: metadata, runtime dependencies (pinned,
  mirroring `requirements.txt`), optional dependency groups (`dev`, `acquisition`, `stitch`), the
  `raman-explorer` console entry point, and tool config (`pytest`, `ruff`).
- **`requirements.txt`** is the canonical install/reproducibility record. It carries the exact pins that
  produced the quantitative results plus the two things `pyproject.toml` cannot express: the CUDA `torch`
  wheel (not on PyPI) and the `uv` setup script. Prefer it for setting up a runtime environment.

### Install

```bash
# Reproducible env (recommended): see requirements.txt for the uv path (installs the CUDA torch first).
python -m pip install -r requirements.txt

# Or, from pyproject (CPU torch; add the CUDA wheel separately for GPU segmentation):
python -m pip install -e .          # editable install; adds the src/ modules to the environment
python -m pip install -e ".[dev]"   # + test/lint tooling
```

### Run

```bash
# From source (no install): put src/ on PYTHONPATH and run the package module. This is how the
# .bat/.vbs launchers start it (they set PYTHONPATH=<repo>/src, then run -m).
PYTHONPATH=src python -m raman.app.napari_explorer --config configs/config.yaml
raman-explorer --config configs/config.yaml                  # after `pip install -e .`
```

## Layout: the `raman/` package (src-layout)

The application is a namespaced package **`raman/`** under `src/`, organised into sub-packages by layer:

```
src/raman/
  core/       app_state, app_config, app_logging, crash_logging, provenance, qt_worker, scale_bar,
              layer_display, landmarks, exclusion_log, blank_ids, sample_pts_cache, canvas_click,
              analysis_seed, acquisition_time
  session/    raman_io, raman_dataset, session_io, session_zarr, session_incremental, bands,
              pointlist_results
  imaging/    preprocess, segmentation, segment_mosaic, cell_*, cells, cut_out_roi, nucleus_*,
              focus_surface, focal_bands, landmark_fit, register_landmarks, registration,
              stitch_montage, background, fl_channels
  analysis/   analysis_ingest, analysis_panel, group_stats(_panel), correlation, gating,
              clustering_panel, embedding_cache, embed_*, heatmap_*, ask_*, help_panel,
              results_snapshot, results_window, diff_display, point_provenance, group_fl
  targeting/  targeting(_*), targeted_acquisition, witec_driver, witec_ui_driver, acquire_cli,
              pointlist_export
  app/        napari_explorer, app_shell, central_swapper, explore_window, bridges, drop_widget,
              scatter_selection, gui_capture, gui_probe
```

Modules import each other by **qualified name** (`from raman.targeting import targeting_common`), and
imports point **DOWN** the layer order `app → targeting/analysis → imaging → session → core`. Placement
was derived from the actual `ast` import graph, not chosen by hand: it has **no top-level import cycle**
and **no top-level upward edge**. The few residual upward references — `provenance→preprocess`,
`session_io→stitch_montage`, and the `targeting↔napari_explorer` pair — are all *lazy*, function-scope
imports; the top-level cycle they would otherwise form is broken by that laziness, so nothing deadlocks
at import time. The reproducible mapping lives in `tools/pkg_map.json`; the one-shot migration tooling
is `tools/pkg_migrate.py`.

Because `src/` is on `sys.path`, `import raman...` resolves without an install. `setuptools` discovers
the package under `[tool.setuptools.packages.find]`, so there is no hand-maintained `py-modules` list to
keep in sync when you add a module. `pip install -e .` is the clean, supported setup path.

### Tests

Per-module unit tests are **co-located** with their module (`src/raman/imaging/test_preprocess.py`). A
small set of cross-cutting tests stays at `src/` root: the GUI golden (`test_gui_golden.py` + its
`gui_golden/` fixtures), the tree-scanning guards (`test_codebase_metrics`, `test_no_dangling_globals`,
`test_no_bare_prints`, `test_self_attrs_exist`, `test_analysis_seed`), the refactor-tooling tests, and a
few integration/config tests that resolve repo-root paths. `src/conftest.py` (at the `src/` root) puts
`src/` on `sys.path` and forces headless Qt; `pytest src` discovers everything.
