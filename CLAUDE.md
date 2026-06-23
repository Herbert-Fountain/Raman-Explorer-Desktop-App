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

## Orientation

- Application source lives in `src/`; pure analysis logic has unit tests in
  `src/test_*.py` (run with `pytest`). The repo backs up source code only — raw
  data and generated outputs are not tracked.
- Main module: `src/napari_explorer.py` (the napari/PySide6 desktop app).

> Other AI tools read `AGENTS.md` instead of `CLAUDE.md`; keep the two in sync if
> one is added.
