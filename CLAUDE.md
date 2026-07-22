# Project guidance for AI coding sessions

## Research notebook — REQUIRED

This repository keeps a dated lab notebook at **`RESEARCH_NOTEBOOK.md`** (repo
root). After any **significant change**, append a new entry (newest first) with:

- the **date** as a heading,
- **motivation** (why the change),
- **what** was implemented,
- **methodological decisions** — call out explicitly anything that affects the
  quantitative/scientific data (e.g. how fluorescence intensity is computed), and
- how it was **verified**.

Write readable prose, not terse commit lines — these notes are reused in the
methods sections of papers. **Commit the notebook entry together with the code it
describes.** Skip the notebook only for trivial, non-scientific tweaks.

Its table of contents is **generated, not hand-kept** — after adding an entry run
`python tools/notebook_toc.py` (it rewrites only the `<!-- TOC:BEGIN -->`…`<!-- TOC:END -->`
block; `src/test_research_notebook_toc.py` fails if it is stale).

## Orientation

- Application source is the `raman/` package under `src/`
  (`src/raman/{core,session,imaging,analysis,targeting,app}/`, imported by qualified name, e.g.
  `from raman.analysis import group_stats`). Pure analysis logic has unit tests co-located as
  `test_*.py` next to each module (run with `pytest`; a few remain at `src/`). The repo backs up
  source code only — raw data and generated outputs are not tracked.
- **Three documented exceptions to "no data"**, all deliberate, all small, and all kept so a future
  session can get oriented without loading a 1.5 GB session — **do not delete them as policy cleanup**:
  `docs/reference-data/` (20 real cell spectra, raw + preprocessed, ~300 KB), `docs/screenshots/`
  (the five app modes, ~1 MB), and `docs/evidence/` (figures + the reproducing helper for findings that
  change how the data are interpreted, ~750 KB). Each carries a README explaining its provenance and
  limits. They are reference material, **not** a precedent for committing datasets.
- Main module: `src/raman/app/napari_explorer.py` (the napari/PySide6 desktop app). Run it with
  `python src/raman/app/napari_explorer.py --config configs/config.yaml` or `python -m
  raman.app.napari_explorer` (with `src/` on `PYTHONPATH`); other CLIs run the same way
  (`python -m raman.<pkg>.<module>`).

> Other AI tools read `AGENTS.md` instead of `CLAUDE.md`; keep the two in sync if
> one is added.
