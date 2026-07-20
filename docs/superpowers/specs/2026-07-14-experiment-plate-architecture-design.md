# Experiment / Plate-based multi-sample architecture — design

**Status:** Design (polished, not yet planned or implemented)
**Date:** 2026-07-14
**Author:** Herb + design session

> **AMENDED (2026-07-20, Herb-accepted):** `docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md`
> is the canonical top layer. It changes two things in this spec: (1) **§3.1 `batch_id`** — no longer a
> free-typed "one batch per experiment" field; it is **derived from/validated against
> `AcquisitionSession.acq_date` + the Seed event and reconciled with the already-shipped `round_id`**
> (a round = a measurement visit; a batch = a biological prep; the split reads the coarsest grouping
> present, well ⊃ round ⊃ batch; migration never maps round→well). (2) The per-cell metadata mechanism
> (§3.2, §12) is now **proven twice** in shipped code (`gate_group` + `round_id`) — generalize it, don't
> build a parallel keying path.

---

## 1. Motivation

Today the app is single-document: **one saved session = one bright-field mosaic = one
implicit sample.** Everything downstream (Targeting Setup, Explore, Results, the
`analysis_ingest` choke-point) keys on cell IDs within one field of view.

Real experiments are plate-based. A single 24-well plate carries up to 24 samples that
share a designed structure (cell types, seeding, media, treatments, timeline, fixation,
staining) and take a long time to acquire one well at a time. The scientist needs to:

- **Design** the experiment on a plate (who goes where, what treatment, what timeline).
- **Record** rich per-sample metadata that then travels with every cell measured.
- **Track** acquisition progress across the plate (which wells are done).
- **Analyze across samples** — and eventually across plates — grouping/correlating by *any*
  recorded variable, with statistics that respect the experiment's structure.

This document designs that system. It is deliberately written so that the **single-plate
level is built first**, while the data model is **cross-plate-ready from day one** so the
larger system never requires a retrofit.

---

## 2. Scope

**Built first (Phase 1, single plate):** the Experiment tab + 24-well plate widget, the
metadata schema + timeline, the layered-scope entry UX, active-sample switching to the
existing tabs, the app-wide color library, and the modular analysis surface with the
statistical test set + advisor at experiment scope.

**Designed-in now, surfaced later:** the Project (cross-plate) level, the confounding /
design-balance *screen*, and advanced hierarchical statistical models. Their **data
structures are v1** (the `(experiment, well, cell)` key and per-cell metadata columns);
only their **UI** is deferred. This is the "design into the data model" principle: the
plumbing is cheap now and is sometimes *impossible* to retrofit onto already-acquired data.

---

## 3. Data model & hierarchy

```
Project            most senior; contains N experiments (references, not copies)
└─ Experiment      one 24-well plate; up to 24 samples
   └─ Sample       one well; many cells
      └─ Cell      one segmented cell; N point spectra + per-cell measures
         └─ Point  one Raman spectrum + its own sub-measures (position, nucleus/cytoplasm, …)
```

### 3.1 Composite identity

Pooled analysis keys every cell on a composite **`(experiment_id, well_id, cell_id)`** so
cell IDs never collide across wells or plates (each well's segmentation independently
numbers cells 1, 2, 3…). `experiment_id` is a **stable UUID** stamped into each experiment
file (not the filename — files move). Points inherit their cell's key plus a sub-index.

**`batch_id` is a first-class field, distinct from well/experiment.** A batch = one physical
prep/day/operator run — the unit across which biological/technical variation is NOT controlled.
A plate's wells are often *one* batch (same prep/day), so **well ≠ batch and plate ≠ batch in
general**. **[2026-07-20 accepted:]** `batch_id` is **not** a free-typed field — it is **derived from and
validated against `AcquisitionSession.acq_date` + the Seed/prep event, and reconciled with the shipped
`round_id`** (`core/acquisition_session.py`; a re-acquisition round is a measurement *visit*, a batch is a
biological *prep* — they don't nest cleanly, so analysis reads the **coarsest grouping present, well ⊃ round
⊃ batch**, and migration maps an old multi-round session to **one well with multiple rounds, never
round→well**). This is the grouping the ML tab's honest cross-validation requires (ML spec §7),
and it is why "grouping by cell" (a leakage control) must not be confused with "leaving out a
batch" (a generalization estimate).

### 3.2 The per-cell row (the linchpin)

Each cell carries a row whose columns come from **three provenances**, all treated
identically by analysis ("pick a variable") but *tagged* by source:

| Provenance | Examples | Produced by |
|---|---|---|
| **Recorded metadata** (broadcast sample→cell) | cell type, passage, treatment, media, seeding density, fixation, stain, wash | user entry |
| **Derived-from-metadata** | cells/cm², hours in culture, hours post-treatment | computed from recorded fields + timeline |
| **Derived measurement** (per cell) | area, FL intensity, **live/dead gate**, spectral features | the imaging/analysis pipeline |

This is an extension of `RamanDataset`'s existing AnnData-style obs columns
(`xs`, `ys`, `area`, `gate_group`). It **generalizes `gate_group`**: instead of one
hard-coded group label per cell, a cell has *N* metadata columns, any of which can play
the role `gate_group` plays today.

### 3.3 Live cells — recorded vs. derived (resolved)

"Live cells / well" is split into two distinct things measured at two times:

- **Seeding density** — live cells *plated* at t₀ (however counted). A **recorded input**;
  the numerator of cells/cm². Metadata.
- **Live/dead status of imaged cells** — determined post-culture by thresholding the
  Fixable-Blue Live/Dead stain. A **derived per-cell measurement** from the existing Explore
  FL gate — *not* metadata. It becomes a groupable column like any other.

Both end up as columns; neither is double-recorded.

### 3.4 Per-point provenance — persisted, not reconstructed

The hierarchy's leaf (Point) must carry, **stored at ingest**, each Raman point's *intrinsic
spatial provenance*: its position, nucleus/cytoplasm **region**, ELLA normalized radius
`r_ella`, and medial-axis frame `(s, t)` — the morphology-adaptive coordinates (robust for both
round Huh7 and spindly pHDF). Today these are **reconstructed on demand**, which can mislabel a
point's region; they must be **persisted** so downstream spatial features are toggleable and
their predictive value can be *tested*, not assumed.

This aligns with the existing per-cell/per-point provenance model
(`docs/superpowers/specs/2026-07-09-per-cell-data-model-design.md`, Phase 1) and is a hard
requirement from the ML tab spec (`docs/superpowers/specs/2026-07-15-ml-tab-design.md` §14).
Note: raw **stage xy is batch-varying and is provenance only — never a model input**; the
intrinsic coordinates above are the model-facing spatial features.

---

## 4. Metadata schema

### 4.1 Layered scope (cascade)

Every field can be set at three scopes; **the most specific wins** (like CSS):

```
Plate default   → all 24 wells        (e.g. cell_type = Huh7, media = DMEM)
  Well-group    → a named set          (e.g. "Dox 200nM" = B1–B3)
    Well         → one well override    (e.g. C4 is the negative control)
```

**No field is locked to a scope** — culture media, cell type, passage, treatment can each
be set at plate, group, or well level, to fit any experiment. The "usual scope" is only a
UI default hint.

A **well-group** is also the "treatment group / positive / negative / technical control"
concept: a named set of wells sharing a condition, carrying the fields its members inherit.
A single well is the degenerate one-member case (treatment can be set directly on one well
without creating a group).

### 4.2 Field catalog (typed)

Numeric fields carry a **unit string**. Types drive analysis (§9–10).

| Field | Type | Notes |
|---|---|---|
| Cell type | categorical | Huh7, pHDF, … |
| Passage # | ordered numeric | ordered → supports trend tests |
| Live cells / well (seeded) | numeric | recorded; numerator of cells/cm² |
| **Cells / cm²** | derived numeric | live cells ÷ well growth area (**~1.9 cm²** for 24-well; stored as a **plate property** so other formats stay correct) |
| Culture media | categorical | |
| Media volume | numeric (mL) | |
| Confluency | numeric (%), **time-series** | recorded per observation day; "confluency at harvest/acquisition" exposed as the scalar analysis column |
| Treatment role | categorical | treatment / +ctrl / −ctrl / technical ctrl |
| Treatment agent | categorical | e.g. doxorubicin |
| [Concentration] + unit | ordered numeric | e.g. 200 nM |
| Treatment volume | numeric (mL) | |
| Treatment duration | numeric (h) | recorded directly or derived from timeline |
| Fixation | categorical + %PFA | unfixed vs X% PFA |
| Stain / dye | categorical **list** | default empty (unstained) or one; supports ≥1 dye, each optionally with conc/incubation |
| Wash buffer | categorical | water / PBS / ammonium formate |
| # washes, wash volume | numeric | |
| Acquired-at | datetime | auto-stamped when a well is measured; drives status/progress |
| **Hours in culture, hours post-treatment** | derived numeric | from the timeline |

### 4.3 Derived fields

Computed once from recorded inputs, then behave like any numeric column:
`cells/cm² = seeded live cells ÷ well growth area`; `hours in culture = acquisition − seed`;
`hours post-treatment = acquisition − treatment start`.

---

## 5. Timeline / event model

The timeline is an **event log**; durations derive from it (rather than typing seed time
*and* harvest time *and* duration separately). Each event has a timestamp and attaches to a
**well-set**.

| Event | Carries | Auto-derives |
|---|---|---|
| **Seed** (t₀) | live cells/well, media, volume | — |
| **Media change** | new media?, volume | — |
| **Treatment** | agent, [conc]+unit, volume, (duration) | hours post-treatment at acquisition |
| **Fixation** | unfixed vs %PFA | — |
| **Stain** | dye(s) | — |
| **Wash** | buffer, # washes, volume | — |
| **Image/Acquire** | (auto-stamped when a well is measured) | hours in culture at acquisition |

A duration typed directly (e.g. "24 h dox") is recorded as-is; otherwise it is derived from
treatment→fixation.

---

## 6. Persistence & file model

- **Experiment file = one plate, fully self-contained.** Holds all 24 samples' heavy data
  (mosaics, segmentation, spectra) — the "Option A" container. Independently openable,
  named/saved, and shareable. Carries a stable `experiment_id` UUID.
- **Project file = a lightweight index** that **references** experiment files by UUID.
  "Add/remove experiment" = link/unlink, **never** copy or delete — removing an experiment
  from a project never touches its data file. An experiment may belong to multiple projects.
  User names and saves project files.
- **Cross-experiment analysis** loads referenced experiment files on demand and pools by
  the `(experiment, well, cell)` key.
- **Color schemes** persist in-file (§8): quantitative/compound schemes at the experiment
  level; shared categorical schemes promotable to the project level for cross-plate
  consistency.
- **Format:** builds on the in-progress zarr session store; per-cell metadata columns live
  alongside the existing obs columns, dataset-constant sample metadata in the store's
  `attrs`, exactly where `area_label`/`built_from` already live.
- **Backward compatibility:** an existing single-well session imports as a **1-well
  experiment** (a plate with one occupied well). No data loss; the old session becomes the
  degenerate case of the new model.

**Runtime memory model (load-bearing — the file holds all wells, RAM does not).** A single
well's `bf_img` is a full `(H,W)` float mosaic and a session is already ~1.6 GB, so 24 fully
materialized wells is tens of GB — infeasible. At runtime the `Experiment` therefore holds
**lightweight per-well handles** (metadata + on-disk store ref + a small per-cell obs table);
only the **active well** (optionally its neighbours) is materialized into a full `AppState`, and
it is **evicted on swap**. Pooled cross-well analysis **streams per-well obs/spectra from the
on-disk stores**, never from 24 live `AppState`s. The on-disk experiment file still contains
every well's heavy data; "self-contained" is a *file* property, not a *memory* one.

---

## 7. The Experiment tab (UI)

A new central-swap mode inserted **between File and Targeting Setup**, using the existing
`ModeRouter` / `CentralWidgetSwapper` infrastructure (no changes to those generics).

### 7.1 Layout

```
┌─ Experiment: "Dox dose-response #3"     [Plate 2 of 4 · Project: Huh7-viability] ─────────┐
│  Color wells by: [ Status ▾ ]      Acquired 11/24  ▓▓▓▓▓▓▓░░░   [Save]  [Add to project] │
├────────────────────────────────────────────────┬─────────────────────────────────────────┤
│          1      2      3      4      5      6    │  Selection: B1–B3  ·  group "Dox 200nM"   │
│   A   ● ● ● ○ ○ ·                                │  Fields (effective value · source)        │
│   B   ◐ ◐ ◐ ○ ○ ·                                │   Cell type  Huh7   · plate               │
│   C   ● ● ● ● ○ ·                                │   Media      DMEM   · plate               │
│   D   ● ● ● ○ ○ ·                                │   Treatment  Dox    · group ◀             │
│   ● acquired ◐ in progress ○ configured · empty  │   [conc]     200nM  · group               │
│                                                  │   Fixation   4%PFA  · well                │
│                                                  │  [ Open B1 in Targeting → ]               │
├────────────────────────────────────────────────┴─────────────────────────────────────────┤
│  Timeline  ●─t0 seed──24h──● media──48h──● dox 200nM (1.5mL, 24h)──72h──● fix + stain      │
│            [+ event]   applies to: [ current selection ▾ ]                                  │
└───────────────────────────────────────────────────────────────────────────────────────────┘
```

### 7.2 Plate widget

- 4×6 grid, rows A–D, cols 1–6. Built with **pyqtgraph** (already a dependency) or a
  `QGraphicsScene` of clickable ellipse items — same tech as the Explore scatter, reusing
  the `_group_color` palette (generalized per §8).
- Click selects; ctrl/shift-click or rubber-band drag multi-selects.
- **Color-by-any-field**: paints wells by any column (status, treatment, cell type,
  confluency, live fraction) — a plate-map heatmap for free, using the same variable list as
  the analysis tabs. Default = Status.

### 7.3 Well status (derived)

`empty` (no sample) → `configured` (metadata set) → `in progress` (targets exported / partial
merge) → `acquired` (spectra merged). The progress bar and "N/24" count statuses.

### 7.4 Cascade-aware inspector

The selection's fields show **effective value + source** ("· plate", "· group", "· well") —
"CSS devtools for metadata." A scope selector on each field chooses where an edit lands.
This is what makes a 3-level cascade transparent.

### 7.5 Entry interactions

- **Bulk edit:** editing a field with several wells selected writes a **well-level override
  on each** selected well.
- **Named group:** a separate explicit "Make selection a named group" action creates a
  reusable, named group (treatment groups, controls) whose fields cascade to members.

### 7.6 Selection vs. active sample

- **Selecting** wells = choosing what to *edit metadata for* (one or many).
- **Opening** a well (double-click / "Open in Targeting →") = making it the single **active
  sample** bound to Targeting Setup / Explore / Results. Those tabs render that well; if it
  isn't acquired, Targeting shows setup-ready and Explore/Results show "no data yet." A
  breadcrumb ("Sample: B1 — Huh7 · Dox 200 nM") shows which well is active.

### 7.7 Groups & timeline editors

A groups manager (name, membership, color) and a timeline editor (horizontal event track via
pyqtgraph time axis + a table for exact entry; each event's "applies to" attaches a well-set).

---

## 8. The color library (app-wide service)

A saved color scheme is bound to the **variable**, not to any one view, and **every**
visualization reads it: the plate map, the Explore scatter, Group Stats difference spectra,
heatmaps, and exported figures. **No plotting code invents its own colors.** This generalizes
the existing `_group_color` (already shared between scatter and BF overlay) into a
**variable → scheme registry** stored in-file.

### 8.1 Type-adaptive encoding

| Color-by | Encoding |
|---|---|
| **Categorical** (cell type, treatment role) | one **hue** per level |
| **Quantitative** ([conc], confluency, passage, seeding density) | single-hue **sequential ramp**, light = low → dark = high |
| **Compound: categorical × quantitative** (drug × dose) | **hue = which drug**, **lightness = concentration** within it (e.g. Dox pale→deep blue, Staurosporine pale→deep red) |

### 8.2 Behavior

- Each variable **owns its saved scheme**; switching the color-by variable **swaps** to that
  variable's scheme (a sensible default if none saved yet). Views are remembered and
  toggleable.
- **Guardrails:** quantitative ramps are **perceptually uniform** (equal steps look equally
  different); categorical hues stay **colorblind-distinct**; **missing** values render neutral
  gray so "missing" never reads as "low."
- **Persistence scope:** quantitative/compound schemes at the experiment level; shared
  categorical schemes promotable to the project level.

---

## 9. The modular analysis surface

A **control bar** on top of the existing analysis tabs (Explore / Group Stats / Ask /
Results) — it feeds them a pooled dataset + a variable; it does not replace them.

```
Scope:  [ Whole plate ▾ ]        pooled: ● 11 wells · 1,240 cells
        ( This well · Selected wells · Whole plate · Project → )
Compare by:   [ Treatment ▾ ]    [ Dox 200 nM ]  vs  [ Control ]        [ Run ]
   — or — Correlate/trend with: [ [dox] ▾ ]      (Jonckheere / Spearman)
Facet / control for:  [ Cell type ▾ ]     ⚠ Balance check ▸
```

- **Scope** picks which cells pool in, keyed by `(experiment, well, cell)`: this well →
  selected wells → whole plate → project (slot exists now; wired later).
- **Variable → operation follows type** (categorical → compare; quantitative → correlate/
  trend), over a multi-sample pool.
- **Facet / control-for** a second variable ("compare treatment *within each cell type*").
- **Visualization is co-primary with the test**: every result pairs p-values with the
  picture — per-group mean spectra with bootstrap (non-parametric) confidence bands, a
  difference/trend spectrum with significance-highlighted regions — colored by the shared
  library.
- **Provenance in every result:** "N cells from M wells across K plates," and any point
  traces back to its sample — stops a single-well artifact from silently driving a result.

---

## 10. Statistics

**Philosophy:** non-parametric by default (empirically estimate the null; don't assume a
distribution shape), matching the existing per-wavenumber permutation test. Parametric
variants are opt-in for when they're genuinely fine.

### 10.1 Test set (per-wavenumber, sharing one correction spine)

| Question | Variable | Non-parametric test | Direction? |
|---|---|---|---|
| Is A different from B? | 2-level categorical | permutation / Mann–Whitney (existing) | n/a |
| Any difference among 3+? (omnibus) | unordered categorical | Kruskal–Wallis | no |
| Which pairs differ? (pairwise) | unordered categorical | pairwise permutation + correction across pairs | n/a |
| Does the phenotype shift monotonically? (trend) | **ordered** ([dox], passage) | **Jonckheere–Terpstra** (preferred) or Spearman | **yes — signed** |
| Correlate with a continuous var | continuous | Spearman + permutation (existing) | yes — signed |

- **Ordered data** (dose, passage) is best tested as a **trend** — it uses the ordering and
  usually has more power than an unordered omnibus. Both JT (preferred) and Spearman are
  offered; both report **direction** (which bands rise vs. fall with dose/passage → a signed
  per-wavenumber trend map).
- **Shared correction spine:** whatever the per-wavenumber statistic, it feeds the existing
  dependence-safe multiple-comparison correction across the spectrum (max-stat FWER /
  permutation-FDR). The advisor swaps the *statistic* by type; the *correction* is reused.

### 10.2 Replicate structure (unit of replication)

The unit depends on the claim:

| Claim | Unit | Approach |
|---|---|---|
| "Dose **changes the population** phenotype" (inference) | the **well** | permute **well** labels (not cell labels); or per-well summary tested across wells |
| "Predict stain from **one cell's** spectrum" (ML) | the **cell** | cell-level is correct — the cell is the unit of interest |

**Default:** for group-difference claims from pooled cells, default to **well-level
(replicate-aware) permutation**, and **flag cell-pooling as pseudoreplication** (pooling
~100 cells × 3 wells as N=300 inflates significance to reflect 300 cells when real
replication is 3 wells). Cell-level analysis is left untouched when that is genuinely the
question (the single-cell ML). This is only possible because the data model carries each
cell's well/plate.

### 10.3 Single-well groups

If a compared condition has only **one well**, well-level inference is *undefined* (n=1 — the
treatment effect is fully confounded with that one well's idiosyncrasies). The advisor keeps
the replicate-aware default when groups are replicated, but when a contrast contains a
single-well group it **warns** that a population claim isn't supported and offers a clearly
labeled **cell-level *descriptive*** comparison (honest about *those* wells; not
generalizable). Exploration stays possible; overclaiming is flagged.

### 10.4 The statistical advisor

Because the schema knows each variable's type, level count, ordering, and replicate
structure, the advisor:

- **Suggests** the appropriate test from those facts.
- **Explains why** in plain language, on demand (these explanations double as Help-doc
  content — see §12).
- **Lets you override** for exploration — nothing is blocked — but shows a **non-blocking
  warning** with the reason (e.g. "You're running a t-test; it assumes normality you haven't
  established — the permutation version makes no such assumption").
- **Defaults non-parametric**; parametric is an explicit opt-in, with the advisor noting when
  it's acceptable.

---

## 11. Confounding / design-balance check

When a grouping variable is chosen, a small cross-tab (**grouping variable × plate/well**)
shows how it's distributed and **warns when it's confounded with batch** — e.g. "cell type is
constant within each plate; this contrast is really plate A vs plate B." Variables that vary
*within* a plate (treatment, per-well events) give clean contrasts; variables constant within
a plate and differing only *across* plates (often cell type, passage, seeding density) are
confounded with plate/batch.

**Phasing:** the **data** for this check is v1 (it's just counting over the
`(experiment, well, cell)` key we're already building); the **screen** is Phase 2. It is the
same infrastructure the leave-one-batch-out ML will later stand on.

---

## 12. Integration points with existing code

Grounded in the current architecture (for the eventual coding agents):

- **New central-swap mode:** `napari_explorer.main()` — add the QAction, insert before the
  Targeting Setup action, add a `_switch_to_experiment` closure, register with `ModeRouter`,
  style with `ModeStyler`. The `CentralWidgetSwapper`/`ModeRouter`/`ModeStyler` generics are
  unchanged.
- **Panel pattern:** follow the `_AskPanel` class-wrap (deps injected keyword-only in
  `__init__`, body in `_build`, exposed via `.root`); keep a thin `_build_experiment_widget()`
  delegator in `main()`. Forms use the `QGroupBox → QVBoxLayout → QFormLayout` pattern from
  `targeting_window.py`.
- **Per-cell metadata columns:** extend `RamanDataset` obs (generalize `gate_group` — **and now
  `round_id`, a second live per-cell grouping column added since this spec was written**, so the
  N-columns mechanism is already proven twice); thread a `sample_meta` / per-cell tags through the
  **single choke-point** `analysis_ingest.build_art_from_merged`, which already pulls `excluded_ids`,
  stamps `round_id`, joins FL by cell id, and validates via
  `RamanDataset.from_art(...).validate_or_raise(...)`. Reuse `round_filter.py`'s view-selection pattern
  for the analysis-surface scope selector rather than inventing a second one.
- **Open cell-dict schema:** `mosaic_cells` dicts already accept ad-hoc keys (`fl`, `excluded`,
  `outline`, `provenance`) — per-cell sample tags stamp on here with no schema change.
- **Persistence:** experiment/plate/sample metadata + color schemes into the session store
  (manifest today; zarr `attrs` + obs columns as that migration lands). Bump the session
  schema version.
- **Color registry:** generalize `explore_window._group_color` into the variable→scheme
  registry every plot reads.
- **Stats:** the per-wavenumber test becomes type-dispatched (permutation / Kruskal–Wallis /
  Jonckheere / Spearman) feeding the existing correction machinery; add well-level (block)
  permutation.
- **Advisor explanations → Help:** the advisor's rationales seed replacement content for the
  currently-stale Help tab.

---

## 13. Build order (phasing)

1. **Data-model spine** — `(experiment, well, cell)` key, per-cell metadata columns, experiment
   file (self-contained plate) with stable UUID, single-well session import. *Cross-plate-ready.*
2. **Experiment tab + plate widget** — grid, selection, status, progress, active-sample switch.
3. **Metadata + timeline entry** — cascade inspector, bulk edit, named groups, timeline editor.
4. **Color library** — variable→scheme registry, type-adaptive encodings, persistence, plate +
   scatter reading it.
5. **Modular analysis surface** — scope selector, variable→operation, faceting, visualization.
6. **Statistics + advisor** — type-dispatched tests (incl. trend + direction), well-level
   replicate-aware permutation, single-well handling, advisor suggest/explain/warn.
7. **Phase 2 (deferred UI on v1 data):** Project/cross-plate level UI, confounding/balance
   screen, advanced hierarchical models, leave-one-batch-out ML.

---

## 14. Open questions / future

- Exact within-well summarization for per-well-mean tests (mean spectrum vs. medoid cell).
- Whether omnibus/pairwise for unordered 3+ groups is v1 or lands with the trend work.
- Multi-dye stain sub-attributes (conc/incubation) — modeled as optional now, surfaced when
  needed.
- Growth-rate as a derived confluency scalar (deferred).
- Hierarchical/mixed-model (parametric) trend as an advanced opt-in alongside JT.
