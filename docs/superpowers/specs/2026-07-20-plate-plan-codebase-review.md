# Experiment/Plate plan — 2026-07-20 codebase-state review + three-lens revision layer

> **Status:** ✅ **ACCEPTED — Herb signed off 2026-07-20.** This is the current canonical top layer for the
> plate/ML program; where it differs from the earlier plate/ML docs, **it wins**. Read this to know *what to
> change before executing*, then those for the parts it does not touch:
> - `specs/2026-07-14-experiment-plate-architecture-design.md` (feature design)
> - `plans/2026-07-15-experiment-plate-ml-program-plan.md` (program plan / Phase-0 blockers)
> - `specs/2026-07-19-ml-plan-revision-and-chemical-priors.md` (prior canonical ML layer)
> - `specs/2026-07-15-zarr-to-plate-bridge-design.md` (storage bridge)
>
> **Why this exists.** The plan was polished 2026-07-14/15 and last re-baselined 2026-07-19. Since then
> `main` advanced again (shape-clustering Phase 0a, chem_priors salvage), and a re-read against `main`
> plus a three-persona review (developer / data-scientist / UX, all Opus-4.8) surfaced deltas that change
> *sequencing and one data-model definition* — **not** the feature itself. Consensus across all three
> lenses: the plan is **fundamentally sound; this is a re-baselining + de-coupling pass, not a rethink.**

---

## Part 0 — Accepted planning decisions (Herb, 2026-07-20 working session)

Locked in a Q&A planning pass after this review was accepted. These drive the first bite-sized plans.

1. **Build order = FOUNDATIONS FIRST.** First implementation work is (a) extract `mode_wiring.py` with a
   delegator table (unblocks adding the tab against the zero-headroom `main()`), then (b) build the
   data-model spine — composite `(experiment, well, cell)` key, `batch_id`↔`round_id` reconciliation,
   per-cell metadata columns — on the **current** session format, Qt-free + unit-tested. No visible UI until
   the spine exists (it is the retrofit-impossible part).
2. **First user-visible milestone = plate grid + cascade metadata inspector + acquisition status/progress +
   active-well switching.** Defer the timeline editor, color library, and cross-sample analysis surface to
   later milestones.
3. **Batch roadmap:** target **≥2 independent batches** (independent prep/acquisition runs — *not* extra
   wells on one plate) to unlock honest leave-one-batch-out, but the data model must **scale to N batches**
   and support **projects growing over time** (the Project level is the cross-plate accumulator; `batch_id`
   is an uncapped grouping column). **Single-batch modeling stays allowed** for exploring group-variable
   differences — the split choke-point refuses only the *generalization label* at `n_batches==1` and still
   shows the within-batch value, loudly labeled "within-batch / optimistic." Generalization claims wait for
   ≥2 batches. (Resolves Decision #3 direction.)
   - **3a. Phase-0 `batch_id` is a PLACEHOLDER (adjudicated 2026-07-20 after the integration review).** The
     Phase-0 spine derives `batch_id` from `acq_date` only (no Seed/prep event exists yet). That is
     **isomorphic to `round_id` (a measurement visit), NOT a biological prep** — a re-acquired well (one
     prep, two days) would over-split into two acq_date labels, which if used as LOBO batches would leak.
     **Decision:** do NOT wire the acq_date derivation into the running caller at Phase 0; leave production
     `batch_id` = the single `"batch0"` (the *correct* one-batch state for the current single-prep data).
     The real biological-prep axis + the `sessions=` caller wiring land with **Phase 1's Seed/prep event**;
     only then is `batch_id` the honest LOBO unit. The derivation mechanism + column exist now so the data
     model is ready; the semantics are honestly labeled a placeholder until Phase 1.
4. **Canonical aggregation A/B → decided by cross-validated predictive ρ** (held-out cells, bootstrap CIs;
   tie → physically-motivated operator), pre-registered before looking at outcomes, decided on the current
   batch now and re-confirmed under LOBO at batch 2. (Resolves Decision #1 / Gap #3.)
5. **RAW per-point data is a first-class, never-discarded requirement (Herb, hard).** Persist and surface to
   the analysis/ML layer, per point: the **raw spectrum**, its **location in the cell**, and (when built) its
   **FL value** — so the effect of *number of spectra per cell* on model performance is testable. Status:
   raw per-point spectra are already saved in `band_results` (`MergedResult.spectra`/`point_spectra`, raw CCD
   cts) but the typed `RamanDataset`/`art` layer exposes only preprocessed → **elevate A19** (surface raw in
   the typed contract) to a hard Phase-0 requirement; **Task 0.5** (measured per-point positions for *normal*
   radial acquisitions — today only dense-grid/OSP capture them) and the pre-registered **per-point FL**
   feature deliver the location + per-point FL. **Honest caveat:** normal acquisitions have only ~2–3
   points/cell, so the "# of spectra" sweep has real range only on **dense-grid (OSP) acquisitions** — a
   study to run on dense data, not routine radial scans. **Per-point FL A/B (Herb, 2026-07-20):** store FL
   **both** whole-cell **and** per Raman point (the pre-registered per-point-FL feature) so the model can be
   evaluated as *point-Raman → point-FL* vs *mean-Raman → cell-FL* — a valid test of whether within-cell
   spatial specificity beats cell-level aggregation. Dependencies: per-point FL **requires** per-point
   position (Task 0.5); "FL at a point" = FL integrated over the laser-spot footprint; and CV must group by
   **whole cell** (points in one cell are pseudoreplicated). Phase 0 only reserves the `point_fl`/`point_xy`
   slots; the computation is the later per-point-FL feature.

---

## Part I — Codebase-state deltas (verified against `main`, 2026-07-20)

| # | Plan/revision assumed | Verified reality now | Consequence |
|---|---|---|---|
| 1 | D6/A2: `main()` = 821, gate 827 → **6 lines** headroom | `main()` = **793**; `MAX_FN_LINES` ratcheted **827→793** on 2026-07-19 → gate **equals** the longest function → **ZERO** headroom | Task 0.1 (extract `mode_wiring.py`) is a **hard blocker**, not "urgent". A new mode is ~15–20 inline lines = instant CI failure. `mode_wiring.py` does not exist. |
| 2 | A1/D8: "no batch/replicate concept anywhere in `src/`"; batch_id is greenfield | **False.** `round_id` is a first-class per-cell obs column (`raman_dataset.py:47,57`) threaded through the single choke-point `analysis_ingest.build_art_from_merged`, `round_filter.py`, `storage_qc.py`, Ask/Results — **backed by** `AcquisitionSession(session_id, acq_date [operator-confirmed ISO], machine_stamp)` in `core/acquisition_session.py`, with `round_of_cell()` enforcing one-cell-one-round | The plan's "generalize `gate_group` into N metadata columns" is **already half-built and proven twice** (`gate_group` + `round_id`). But `batch_id` and `round_id` now **overlap** and must be reconciled — see Part III. |
| 3 | §6.5 chemical-prior asset "to be built" | `analysis/chem_priors/` already has `band_assignments.json` + `.py` + tests **and** `band_scores.py` | Route-A asset is partly built; §6.5 should be reworded "extend", not "create". |
| 4 | A19/D5: raw not persisted; 3-way aggregation inconsistency | Confirmed: `RamanDataset.X` is **preprocessed-only** (no raw field); `preprocess(mean)` (Group-Stats) vs `mean(preprocess)` (nucleus/cytoplasm paired test) vs `coprimary.py` order all ship and **do not commute** (arPLS+L2 nonlinear) | The inconsistency taints **shipped** Group-Stats/nucleus numbers **today** — pull its fix forward to gate Phase 3, not bury it in Phase-4 ML prep. |
| 5 | "zarr first" sequencing | `session_zarr.py` (`SCHEMA_VERSION=1`) exists but is **UNWIRED** — zero production callers | Putting the full zarr migration on the critical path blocks all visible plate work. The data-model spine is format-independent — decouple it. |
| 6 | Phase 0 status | `session/experiment.py`, `analysis/ml/`, `mode_wiring.py`, `batch_id`, `experiment_id`: **none exist**. God-functions persist: `main()`=793, targeting `open()`=742, explore `open()`=575 | Phase 0 is essentially unstarted. |

---

## Part II — Prioritized revisions (three-lens synthesis)

Tags: **[D]** developer · **[S]** data-scientist · **[U]** UX. "★" = all three lenses independently raised it.

### P0 — do before any plate code

1. **★ Reconcile `batch_id` with the shipped `round_id`/`AcquisitionSession` axis. [D][S][U]** This is the
   single most important change and the one real fork (Part III). Do **not** build `batch_id` as an
   independent free-typed column parallel to `round_id`.

2. **Re-baseline Task 0.1 as a hard blocker and add a delegator table. [D][U]** Extract `mode_wiring.py`
   as the **first commit**, before any Experiment code. Lift the QAction/`insertAction`/`ModeStyler`/
   `triggered.connect`/`register` block into a module keyed by a **delegator table** so the Experiment mode
   *and every later tab* each add **~1 line, not 15–20** against a zero-headroom ceiling (OSP's Field
   Reconstruction tab just paid this tax). Update the stale "6 lines / 827" numbers in D6/A2.

3. **Build the data-model spine by generalizing the existing obs-column mechanism, on the current format. [D]**
   Add `experiment_id`/`well_id`/`batch_id` + metadata columns as art keys + `RamanDataset` fields **exactly
   the way `round_id` was added** (the "12→13 key" work), stamped per-cell in `build_art_from_merged`; reuse
   `round_filter`'s view-selection pattern for scope. **Decouple from zarr:** build on today's session format
   (additive obs columns + `(experiment_id, well_id)` attrs), keep the bridge's B.5 namespace-reservation so
   zarr is a drop-in backend later — zarr becomes what the spine migrates *onto*, not a prerequisite.

4. **Pin the canonical aggregation operator as a standalone task gating Phase 3, with a *pre-registered*
   selection metric. [S]** Promote D1/A15 out of Phase-4 ML prep: unify all three sites to one operator
   (test that `art['spectra']`, the nuc/cyto per-cell vector, and any pooled vector share it); make it an
   **exit gate for the Phase-3 analysis surface**. Critically, **pre-register how "wins" is decided** for the
   `preprocess(mean)` vs `mean(preprocess)` A/B — a held-out/CV criterion chosen a-priori, **not** the
   in-sample ρ that looks best (that is the garden-of-forking-paths the rest of the plan scrupulously avoids).
   If within CI, default to the physically-motivated operator and report both as a sensitivity arm.

### P1 — build-order / integrity

5. **Make the per-well handle the single source of truth from day one — even in single-well mode. [D]**
   Route the one active well through the same serialize→handle→restore path continuously (not a
   multi-well-only branch), with a dirty-guard mirroring the existing re-segmentation confirm. Exercising the
   swap with N=1 keeps it from rotting and makes multi-well a no-op extension. (No `QUndoStack` exists; a
   single missed per-well widget field = silent cross-sample contamination the fast suite won't catch —
   guard with the offscreen GUI harness.)

6. **Make the replication doctrine read the *coarsest* grouping present (well ⊃ round ⊃ batch), not
   `batch_id` alone. [S]** Cells from round 1 vs round 2 of one re-acquired well are repeated measures, not
   independent; `storage_qc` already treats round as a stratum. The advisor must pick the coarsest grouping
   for the permutation unit, and distinguish **"cross-day measurement reproducibility"** (leave-one-round-out)
   from **"cross-batch biological generalization"** (leave-one-batch-out).

7. **Validate A14 canonical-grid resample/drift thresholds on the *existing* multi-round well now. [S]** WITec
   grating repositioning + per-session `crop_range` between visits means a re-acquired well can already hold
   rounds on offset axes — the silent column-misalignment failure A14 guards is **reachable on real data
   today**, not a ≥2-batch future concern. Set residual/drift thresholds from that real data (A9 doctrine),
   record per-round axis provenance + max residual in the manifest.

8. **Build the cascade resolver, split-governor, and color registry as Qt-free pure modules with
   mutation-checked guards, before any UI. [D][S]** The integrity-carrying logic (CSS-cascade resolution;
   no-batch-spans-train/test + n_batches==1 refusal + FL-leak + resample-or-refuse; variable→scheme mapping)
   belongs in pure modules like `analysis_ingest`/`round_filter`/`storage_qc`, each with a test proven to go
   RED on the bug it guards. Extend the leak-guard set to the chem-prior variance/relevance filters (§6.5.5
   E1/E2) and MCR-ALS basis estimation (§6.5.9).

### P2 — UX (highest-value polish, not a redesign)

9. **Make active-sample state globally + persistently visible; promote explicit "Open" over double-click. [U]**
   Contamination happens where the breadcrumb *isn't* (Explore/Results). Put a persistent color-coded
   "Sample: B1 — Huh7 · Dox 200 nM" strip in the always-visible menubar and echo the active well in the
   Explore/Results tab headers. Make "Open B1 in Targeting →" the primary activation; keep double-click as a
   shortcut, not the only door.

10. **Unify the `round_id` filter and the §9 Scope selector into one control family. [U]** Otherwise the
    scientist faces two overlapping "which cells am I looking at" widgets with two mental models. One
    "which cells pool in" surface with facets for well, round/visit, and batch, defaulting to the safe
    combined view.

11. **Cascade inspector: read-first / edit-on-demand; bulk-edit scope explicit, not silent. [U]** Default to a
    compact "effective value + `· plate/group/well` tag"; reveal scope dropdowns only under an explicit Edit
    affordance. On multi-well edit, **state the landing scope out loud** ("sets Fixation on 3 wells as a
    well-level override") or offer "make these a group" — §7.5's silent well-level pinning defeats the
    cascade. Offer a "Simple" per-well form as the default entry mode, cascade as "Advanced."

12. **Name concrete CVD-safe color defaults and fix the compound colormap. [U]** `_group_color` is
    categorical-only today; the quantitative + compound paths are net-new. Enforce **cividis** (sequential),
    **Okabe–Ito** (categorical), **gray** (missing) in the registry. The compound hue×lightness (deep-blue
    drug vs deep-red drug at matched lightness) is the classic red-green failure — draw hues from the CVD-safe
    set + add a labels/texture fallback.

13. **Persistent statistical warnings attached to the result and its export, not a dismissible toast. [U]**
    A dismissed toast is exactly how pseudoreplication ships into a figure. Render the advisor warning +
    "N cells from M wells across K plates" as a persistent caption; pre-select the safe well-level option;
    label the risky cell-pooling one "descriptive only — not generalizable."

**Smaller, cheap:** spell out/capitalize the §7.1 mockup labels (`[conc]`→Concentration, `+ctrl/−ctrl`→
Positive/Negative control, `N/24`→"Acquired 11 of 24"); keep acquisition status on a separate visual channel
(ring/glyph) from color-by-field (fill); show timeline-derived quantities as read-only chips; default timeline
events to plate-wide with per-selection override; add a plate-design confound QC (treatment confounded with
day; edge/row position confounds) at acquisition-design time, reusing the metadata the well-group machinery
already holds.

---

## Part III — The one decision that needs Herb (a genuine scientific fork)

**How does `batch_id` relate to the shipped `round_id`/`AcquisitionSession` axis?** This is not cosmetic —
"honest LOBO," the n_batches==1 refusal (the plan's crown jewel), and every cross-sample claim rest on the
batch definition.

The semantics do **not** cleanly nest:
- `round_id`/`session_id` = a **measurement visit** (a day the coverslip went on the scope), `acq_date` =
  its operator-confirmed date. Lives **below** well (repeated visits to the same glued coverslip).
- `batch_id` (plan) = a **biological prep / operator run** — the unit across which biology/technique varies.
- A re-acquisition round is a different day → almost always a different *measurement* session, but **not
  necessarily** a different biological *batch* (same prep imaged across days). Conversely, two wells from
  different preps seeded the same day are different batches that could share an `acq_date`.

**✅ ACCEPTED DECISION (Herb, 2026-07-20):** treat `batch_id` as a **coarser grouping derived from, and
validated against, `AcquisitionSession.acq_date` + the Seed/prep event — not a free-typed parallel column.**
The governed split's "coarsest available grouping" reads `batch_id` when present, else falls back to
`session_id`/`round_id`; the advisor **labels which it used** ("cross-day measurement reproducibility" vs
"cross-batch biological generalization"). **Migration rule (hard):** an existing multi-round session becomes
**one well with multiple rounds/batches — never round→well** (mapping rounds to wells would turn
re-acquisition of the *same* cells into fake "different samples", inflating n and faking generalization — the
exact pseudoreplication the doctrine refuses). Validate the whole reconciliation on the existing re-acquired
well, which already has ≥2 rounds. *(This supersedes the earlier "prompted, one-batch-per-experiment default"
in `planning-gaps-and-decisions.md` D2 / Decision #2 / Gap #4.)*

---

## Part IV — Keep as-is (do not over-revise)

All three lenses explicitly flagged these as correct — leave them alone:
- **The lazy per-well memory model** (materialize only the active well, evict on swap, stream pooled analysis
  from per-well stores). A ~1.6 GB single-well session means 24 resident `AppState`s genuinely won't fit.
- **The scientific spine:** well-level replicate-aware permutation default, pseudoreplication flag,
  n_batches==1 generalization refusal (labeled within-batch/optimistic), FL-as-feature forbidden,
  resample-or-refuse onto a canonical grid — and the single governed split choke-point with grid/crop/
  preprocessing fitted **inside** it. (Make the refusal *constructive*: still show the within-batch value,
  loudly labeled — don't just block.)
- **Raw-spectrum-first with chemical priors as an optional, LOBO-gated complement** (never a hard restriction
  to known bands); §6.5.6 leakage discipline.
- **The additive zarr schema principle** (v1 store *is* the future per-well store; plate adds columns inside +
  indices above, never a rewrite) — right even though the *sequencing* (zarr-before-plate) should change.
- **The unified three-provenance "pick a variable" model**, color bound to the variable (one registry every
  plot reads), tab named "Experiment" between File and Targeting Setup, the explain-and-warn (non-blocking)
  advisor, and old-session-imports-as-a-1-well-experiment.
