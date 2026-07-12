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
python src/napari_explorer.py --config configs/config.yaml   # how the .bat/.vbs launchers start it
raman-explorer --config configs/config.yaml                  # after `pip install -e .`
```

## The flat-layout caveat (and the planned fix)

The application is ~83 **flat modules** directly under `src/` that import each other by top-level name
(`import targeting_common`, `from gating import ...`). This works because `src/` is on `sys.path` (the
launcher runs the script from `src/`; the test suite adds it in `src/conftest.py`). Consequences:

- `pyproject.toml` must enumerate the modules under `[tool.setuptools] py-modules` (setuptools will not
  auto-discover a directory of many top-level modules with no package). **Keep that list in sync** when
  you add an app module.
- Installing puts those modules at the environment's top level (namespace pollution) — acceptable for a
  single desktop app, not for a library.

### Planned: convert to a src-layout package

The clean fix is a real package: move `src/*.py` → `src/raman_explorer/*.py` (with `__init__.py`) and
rewrite intra-project imports to `from raman_explorer import ...`. It is deferred because it touches
**every** import across ~170 files, the two launchers, `conftest.py`, and a dynamic
`importlib.import_module("preprocess")` in `preprocess.py`, and must be applied atomically (a
half-applied rewrite breaks the app). When done it removes the `py-modules` list and the `sys.path`
shims, and makes `pip install -e .` the single supported setup path. Gate the conversion on the full
fast suite plus a real app boot.
