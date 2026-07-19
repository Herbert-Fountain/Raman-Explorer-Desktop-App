# Implementation kickoff prompt — "Band Assignments" viewer tab (Results)

**Status:** Ready-to-execute implementation prompt (no code written yet).
**Created:** 2026-07-19. **Branch:** `docs/ml-plan-revision-2026-07-19`.
**Relationship:** a low-risk *viewer* precursor to the ML chemical-prior work. Its data asset is
schema-identical to, and reused by, **§6.5** of
`docs/superpowers/specs/2026-07-19-ml-plan-revision-and-chemical-priors.md`. Building it now lets the
scientist QC literature band assignments against real 532 nm single-cell spectra **before** the full ML
plan is implemented.

> Scope guardrail: this is a **pure viewer** — no prediction, no spectral decomposition, no new
> dependencies. Route-A (assignment-table) *display only*. Everything ML-facing is deferred.

---

## Goal

Add a new tab in the **Results** analysis area, immediately to the right of **Group Stats**, that shows
the current session's Raman spectrum with **vibrational-mode / biomolecule assignments** overlaid on the
plot, and a **linked table** of those assignments below it.

## Context / read first (do not re-derive)

- `docs/superpowers/specs/2026-07-19-ml-plan-revision-and-chemical-priors.md` **§6.5** — this tab's data
  asset must use the **same schema** as §6.5.2's `analysis/chem_priors/band_assignments`
  (`center_cm1, lo_cm1, hi_cm1, biomolecule, mode, source, source_confidence, n_sources`) so it is
  reusable by the later ML work. §6.5.3 (overlap = soft multi-membership) and §6.5.4 (confidence, and the
  two-widths distinction: assignment *range* ≠ intrinsic *lineshape*) govern how bands are drawn.
- Existing analysis-tab pattern to copy **exactly**: the most recent tab,
  `raman/app/field_reconstruction_panel.py` + its wiring (`_build_field_reconstruction_widget` closure in
  `napari_explorer.py`, injected via `AnalysisPanel(build_field_reconstruction=…)`, added with
  `tabs.addTab(...)` in `analysis_panel.py`). Also mirror the class-wrap style of `_AskPanel` (deps
  injected keyword-only in `__init__`, body in `_build`, exposed via `.root`).
- Data access: read the active dataset through the panel `ctx` (`ctx.get_data()` →
  `RamanDataset.from_art(...)`); use `wn` (wavenumbers) and `X` (per-cell preprocessed spectra). The mean
  spectrum = `X.mean(0)`, with a `±std` band — reuse the "group mean ± std" pyqtgraph style already in
  `group_stats_panel` (and the `_draw_diff_on` / spectral-overlay helpers).

## Pre-registered decisions (implement these; don't re-litigate)

1. **Spectrum shown (v1):** the **mean ± std of all non-excluded cells** in the loaded session,
   preprocessed (`art['spectra']`). Add a small selector with two options: `Preprocessed (L2)` (default)
   and `Raw (co-primary)` via `coprimary.py`, so bands can be checked against an un-normalized shape.
   Group/per-cell overlays are a *stretch*, not required.
2. **Assignment data:** ship a curated, **cited** `analysis/chem_priors/band_assignments.json` asset
   (schema above). Populate it **from the cited sources** — Movasaghi 2007 (doi:10.1080/05704920701551530),
   Talari 2015 (doi:10.1080/05704928.2014.923902), De Gelder 2007 (doi:10.1002/jrs.1734); RamanBioLib
   peaks (Terán 2025, doi:10.1016/j.chemolab.2025.105476) may be used **only with ODbL attribution** and
   is optional for v1. **Every row carries its `source`.** Do **not** invent assignment values; if unsure,
   omit the row. Seed with the genuinely-canonical, beyond-dispute bands first and expand from the
   sources. Schema example (these three are illustrative — verify/expand from sources, one citation per
   row):
   ```json
   [
     {"center_cm1":1004,"lo_cm1":1000,"hi_cm1":1006,"biomolecule":"protein (phenylalanine)","mode":"aromatic ring breathing","source":"Movasaghi 2007","source_confidence":"core","n_sources":3},
     {"center_cm1":2850,"lo_cm1":2840,"hi_cm1":2860,"biomolecule":"lipid","mode":"CH2 symmetric stretch","source":"Czamara 2015","source_confidence":"core","n_sources":3},
     {"center_cm1":1655,"lo_cm1":1650,"hi_cm1":1680,"biomolecule":"protein (amide I); also lipid C=C","mode":"amide I C=O stretch","source":"Talari 2015","source_confidence":"core","n_sources":3}
   ]
   ```
   Aim for ~30–60 well-established bands across protein / lipid / nucleic-acid / carbohydrate. **Overlap
   is expected and must be represented** (a region may list several biomolecules, or appear as multiple
   rows) — never collapse it to one label.
3. **Plot overlay:** for each assignment within the displayed wavenumber window, draw a shaded
   `LinearRegionItem` spanning `[lo_cm1, hi_cm1]` (opacity ∝ `source_confidence`) plus a light center
   line and a `TextItem` label (`biomolecule` / `mode`). To avoid clutter, show labels only for
   **filtered/visible** rows or on hover.
4. **Table below the plot:** sortable columns `Center (cm⁻¹) | Range | Vibrational mode | Biomolecule(s)
   | Source | Confidence`, with a **visibility checkbox** per row and a filter box (by biomolecule class
   and confidence tier). **Bidirectional linking:** selecting a table row highlights/centers its band on
   the plot; hovering a band selects its row.
5. **Windowing honesty:** only overlay assignments whose center falls inside the measured/cropped wn
   range; list out-of-window assignments in the table greyed-out and labeled "outside measured range," so
   nothing is silently dropped.

## Explicitly out of scope (defer to the ML §6.5 build)

Reference-spectrum decomposition / biomolecular abundances; the decomposition residual + coverage map;
learnable/kernel confidence weighting; any prediction or LOBO evaluation; RamanBioLib full bundling. This
tab is Route-A *display only*.

## Integration constraints (verified against `main` @ 84f7f83)

- **`main()` is at 821 lines vs the CI gate `MAX_FN_LINES = 827`** (`test_codebase_metrics.py`). A new
  tab's wiring will likely push it over. **Pre-flight:** measure `main()` after wiring; if it would reach
  ≥827, first extract the analysis-tab wiring (or do program-plan Task 0.1 mode-wiring extraction) as a
  **separate prerequisite commit**, then add the tab. Do not ratchet the gate.
- Panel: class-wrap `_BandAssignmentsPanel` + thin `build_band_assignments_widget(...)` factory returning
  `.root`; add via `AnalysisPanel.addTab` + a `build_band_assignments=` delegator; **getattr-guard** the
  wiring.
- No new dependencies (numpy + pyqtgraph + PySide6 only). The compute is trivial (mean + membership
  lookup) → synchronous is fine; snapshot any `art` reads on the main thread.
- Keep all assignment-loading + wn-mapping logic in **Qt-free pure functions** (`analysis/chem_priors/…`,
  the `cell_geometry`/`analysis_ingest` pattern).

## Testing & verification (required)

- Qt-free unit tests over numpy for: (a) `load_band_assignments` (schema validation, rejects malformed
  rows, refuses on unknown fields); (b) `assignments_in_window(table, wn)` (correct in/out-of-window
  partition, multi-membership preserved); (c) confidence→opacity and range→region mapping.
- **Headless panel-boot smoke test** — this is a construction/widget-wiring change, so the fast suite
  will pass even if the panel build crashes (blank napari welcome). Run `gui_capture --scenario coverage`
  (or add a `band_assignments` scenario) and confirm the tab builds and renders on the real session.
- Full fast suite green incl. `test_codebase_metrics`, `test_no_dangling_globals`, `test_self_attrs_exist`.
- **Research notebook:** append a dated `RESEARCH_NOTEBOOK.md` entry (motivation, what, the
  assignment-source provenance + any licensing note, verification) and commit it **with** the code.
  (Heads-up: another session may be editing the notebook — expect a possible merge conflict there.)

## Acceptance

On `Save_Session_21_Date_7_7_26.zip`, the Results area shows a **Band Assignments** tab beside Group
Stats; it plots the session mean spectrum with cited band overlays and a linked, filterable table;
overlapping assignments render as multiple labels; nothing outside the measured window is silently
hidden; assignment values trace to a cited source; fast suite + headless boot green.

---

## Notes

- The JSON asset is **schema-identical to §6.5**, so curating the assignments here is simultaneously
  curating the ML plan's `band_assignments` table — the viewer doubles as the QC tool for the chemical
  prior.
- Alternative sourcing: pulling directly from RamanBioLib's CSVs is possible but adds ODbL
  attribution/share-alike handling and covers only 450–1800 cm⁻¹ (no CH-stretch). Keep v1 hand-curated;
  treat RamanBioLib import as a follow-on.
