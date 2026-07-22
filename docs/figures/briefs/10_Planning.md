# Planning — 7 figures

| ID | Status | Priority | Title |
|---|---|---|---|
| F103 | KEEP | core | Built, specified, or paused: a status board for the whole platform |
| F104 | MERGE→F103 | core | The program as a dependency graph: what is gated on what |
| F105 | MERGE→F21 | supporting | Is a batch a measurement visit or a biological prep? |
| F106 | KEEP | core | The outer loop: every result names the next acquisition |
| F107 | MERGE→F106 | supporting | How much more data? The learning curve you are allowed to draw on one batch |
| F108 | MERGE→F103 | deep | Nothing is abandoned silently: the paused, deferred and shelved register |
| G17 | KEEP | core | The scale envelope of a 24-well plate |

---

> **COMPLEXITY FIX** — After absorbing F104, F108 and F113 this is four registers stacked - the bullets-in-a-box failure at four times the size.
>
> *Fix:* One matrix: rows = named subsystems, four columns only (state built/specified/paused, evidence link, what it is gated on, why it stopped). Colour encodes state, no prose in cells. Anything needing a sentence goes to a notes reference-slide.

### F103 — Built, specified, or paused: a status board for the whole platform

**Section:** Planning · **Priority:** core · **Type:** Three-column status board (BUILT & MERGED / SPECIFIED, NOT BUILT / PARTLY BUILT & UNWIRED), one row per feature with its source doc

**Why this figure exists**

A doctoral committee's first question about a five-year software-heavy project is "what actually exists right now, and what is a slide?" Without this board the presenter narrates capability in the present tense and a reviewer cannot tell that the ML tab is a 298-line written specification while the Experiment tab is merged code on `main`. It also protects Herb in the other direction: the unbuilt work is not hand-waving — every item in the middle column has a dated design document with a numbered build order that can be handed over on the spot. The right column is the honest awkward one: code that exists but has no production caller, which a naive "lines of code" claim would silently count as shipped. Fixing the current state here is what makes every later planning figure (dependency graph, paused register, learning curve) interpretable.

**The one takeaway**

*Everything not built is a written, reviewed specification with a defined build order — not an ambition.*

**What it must show**

Three status columns. Every row carries a feature name and, beneath it in mono, its source of truth. All facts below are verified against the repo on 2026-07-21 unless flagged.

*Column A — BUILT & MERGED (on `main`; verified by git log + notebook entry)*
- **Experiment/plate Phase 0 — per-cell data-model spine** · `session/experiment.py` · RESEARCH_NOTEBOOK.md 2026-07-20 (file exists; `test_experiment.py` beside it)
- **Phase 1 M1+M2 — multi-well container + guarded active-well swap** · `session/experiment.swap_active` + `app/well_swap.WellSwapDriver` · notebook 2026-07-20
- **Phase 2 — Experiment tab wired into `main()`; menubar reads File · Experiment · Targeting Setup · Explore · Results** · `app/experiment_panel.py` · notebook 2026-07-20
- **Canonical staleness signature (`BuildRecipe`)** · `analysis/build_recipe.py` · commit `678a1d7` (verified in `git log`)
- **Optimal Sensor Placement, phases 1–2 (accuracy-vs-N field reconstruction)** · `analysis/field_reconstruction.py` · notebook 2026-07-18 / 2026-07-19
- **Ask tab: equivalence (TOST) + Nuclear vs Cytoplasm paired test** · `analysis/ask_panel.py` (`tmpl_combo.addItem("Nuclear Vs Cytoplasm", "nuc_cyt")` at line 1188; TOST renderer at line 643) · notebook 2026-07-18

*Column B — SPECIFIED, NOT BUILT (written spec + build order; no code)*
- **ML tab — virtual-staining model development, evaluation, registry** · `docs/superpowers/specs/2026-07-15-ml-tab-design.md` — 298 lines, 17 numbered sections, build order §16 = 6 steps. Verified: no `src/raman/analysis/ml/` directory exists.
- **Modular analysis surface + statistics advisor (Phase 3)** · plate design §9–§10
- **Color library (variable → scheme registry)** · plate design §8
- **Timeline / event model** · plate design §5
- **Cross-plate Project level** · program plan §B "later" row (depends on Phase 1); plate design §13 item 7
- **Phase 5 — deep models + virtual-staining panel · GATED** · program plan §B, verbatim: "Phase 5 is gated, not scheduled… Trigger: ≥N cells across ≥3 batches AND the classical zoo has plateaued on honest CV." **`N` is left literally as `N` in the source — [PLACEHOLDER — presenter to supply] if a concrete cell count is wanted.**

*Column C — PARTLY BUILT & UNWIRED (code exists, no production caller)*
- **Zarr session format** · `session/session_zarr.py`, `SCHEMA_VERSION = 1` — "exists but is **UNWIRED** — zero production callers" (`2026-07-20-plate-plan-codebase-review.md` item 5). Verified: the only importers of `session_zarr` in `src/` are the module itself and its test.
- **Shape clustering, phases 3–5** · phases 0–2 shipped as a **viewer** (~150 tests); the promote-to-grouping-variable path is not wired, so "nothing can produce a wrong statistic today" · `docs/superpowers/specs/2026-07-19-shape-clustering-STATUS.md`
- **Band-score axes** · fully built + reviewed on `feat/band-score-axes` (17 commits, 1,828 tests green), **not merged**; spec and plan carry a SHELVED banner · RESEARCH_NOTEBOOK.md 2026-07-19
- **M4 art-persistence cache** · "DEFERRED, not cancelled" — caching would be benchmarked against an inflated build; 8 guards G1–G8 recorded in advance · `2026-07-20-m4-swap-cost-measurement-and-rescope.md` §2, §4
- **Phase-1 M3 — on-disk plate index** · the app bootstraps a **1-well** experiment via `import_legacy_session`; multi-well plate authoring waits for M3 · `2026-07-20-phase2-experiment-tab-plan.md`

*Provenance strip (bottom-left, ANNOTATION)*
- Live counts on 2026-07-21: **133 non-test modules · 136 test files** under `src/` (counted with `find`). README's "130 modules / 45,003 LOC / 134 test files" is dated — do not quote it as current.
- CI ceiling: **`MAX_FN_LINES = 796`** (`src/test_codebase_metrics.py:17`), ratcheted 793→796 on 2026-07-20 for the Experiment-tab wiring; `main()` is still the longest function, next is `targeting_window.open()` at 742.
- **Total passing test count: [PLACEHOLDER — presenter to supply]** (re-run `pytest --collect-only`; the CODEBASE_HEALTH.md figure of 1,132 is a 2026-07-14 snapshot and drifts).

**Layout**

Canvas 13.333 × 7.5 in. Margins left/right 0.55 in, top 0.45 in, bottom 0.40 in. Live width 12.23 in.

1. **TITLE band**, y 0.45–1.20 in. Title at the left margin, one line, TITLE 28 pt / 600, `INK`. Right margin, same baseline: section tag `PLANNING`, ANNOTATION caps, `INK-2`. Above it, top-right: `F103` in ANNOTATION mono, `INK-2`.
2. **BODY**, y 1.30–6.20 in, three equal stacks. Panel width **3.88 in** each, horizontal gutter **0.30 in** (3 × 3.88 + 2 × 0.30 = 12.23 in exactly). **No outer panel rectangle is drawn** — the column is just its header plus a stack of row blocks, so the board reads as three vertical runs rather than three boxes.
3. **Column headers**, y 1.30–1.80 in. Status word in HEAD 20 pt / 600, ALL-CAPS, +40/1000 letterspacing, `INK`: `BUILT & MERGED` · `SPECIFIED, NOT BUILT` · `PARTLY BUILT & UNWIRED`. Directly beneath, ANNOTATION 13 pt `INK-2`: `ON main — GIT + NOTEBOOK` · `WRITTEN SPEC + BUILD ORDER` · `CODE EXISTS, NO CALLER`. A 4 px full-width status stripe sits under each header in that column's status fill (the key, stated once).
4. **Row blocks**, first row top at y 1.90 in. Each block **3.88 × 0.64 in**, vertical gap **0.09 in** (6 rows fill 1.90 → 6.19 in; column C has 5 rows and simply ends higher — the empty space is left empty). Block = `PANEL` fill, 1 px `RULE` border, no shadow, no rounded corners, inner padding 0.14 in. Line 1: feature name, LABEL 16 pt / 500, `INK`, one line. Line 2: source doc, ANNOTATION 13 pt **JetBrains Mono**, `INK-2`. Bottom edge: the 4 px BUILD-STATUS stripe, full block width.
5. **The single gate glyph.** On row B6 (Phase 5) only, a `GATE` diamond 0.42 in across sits flush at the block's right inner edge, vertically centred: `INK` outline, `PANEL` fill, containing `≥3 batches?` in ANNOTATION. Nothing else in the figure gets a glyph.
6. **Footnote line**, y 6.28–6.47 in, spanning columns B–C, ANNOTATION `INK-2`, one line.
7. **Provenance strip**, y 6.28–6.47 in, under column A, ANNOTATION `INK-2`, two short lines allowed at 13 pt if line 1 stays under the column width.
8. **TAKEAWAY strip**, y 6.65 in, height 0.45 in, full width: 3 px left rule in `SOFTWARE` `#46618C`, then the takeaway sentence in HEAD 20 pt / 600, `INK`.

Reading order is strictly left → right across headers, then top → bottom within each column. **No locator inset** — this is a Planning figure, so per the system that bottom-right space stays empty; nothing may occupy it.

**Color & style application**

- **Status encoding = the BUILD-STATUS stripe motif (§6.11), and nothing else.** BUILT & MERGED → solid `SOFTWARE` `#46618C`. SPECIFIED, NOT BUILT → `NEUTRAL-3` `#98A1AC` with **vertical hatch** (the system's fixed "planned / not-built" hatch angle). PARTLY BUILT & UNWIRED → `NEUTRAL-2` `#BFC6CF` at 50 %, flat.
- **Deliberate in-system simplification:** the system prints the status word at each block's bottom-right. Because every block in a column shares one status, the word is **hoisted once into the column header** instead of repeated 17 times. Redundancy is preserved four ways: stripe fill value, hatch presence, column position, header word.
- Row blocks: `PANEL` `#F5F7FA` fill, `RULE` `#C7CDD6` 1 px border. **The layer-block's left accent bar is omitted** — in the system it encodes Qt-purity, which is not this figure's variable, and reusing it would be a semantic collision.
- Type: feature names `INK` `#1F2937`; source docs and all secondary text `INK-2` `#5B6572`. Module paths, commit hashes, branch names and `MAX_FN_LINES = 796` are literal machine strings → JetBrains Mono at the same size as the surrounding step.
- `GATE` diamond: `INK` outline, `PANEL` fill — the system's neutral-until-branched geometry, drawn without arms here because no branch is being taken in this figure.
- Takeaway rule and the BUILT stripe share `SOFTWARE` `#46618C`, the figure's dominant semantic colour.
- **No reserved hue appears at all** — no `RAMAN-532`, `FL1`, `FL2`, `CELL-EDGE`, `NUCLEUS`, `SIG`, `PROBLEM`, `FIX`. In particular `PROBLEM` crimson is deliberately kept out: "unwired" is a scheduling decision, not a defect, and colouring it crimson would indict working code.
- Grayscale/deuteranopia: the three stripe fills are `#46618C` (L*≈40), `#98A1AC` (L*≈65) and `#BFC6CF` at 50 % (L*≈85) — ≥25 L* apart pairwise, plus hatch and position.
- Dark variant: swap to `PAPER` `#12161B`, `PANEL` `#1B2129`, `RULE` `#39414B`, `INK` `#EDEFF2`, `INK-2` `#A6AEB8`, `SOFTWARE` `#7C9BC9`, `NEUTRAL-3` `#6E7883`, `NEUTRAL-2` `#454E59`. Hatch angle, geometry and layout identical.

**Annotations & callouts**

- Title: `Built, specified, or paused: a status board for the whole platform`
- Top-right: `F103` · Section tag: `PLANNING`
- Column headers: `BUILT & MERGED` / `SPECIFIED, NOT BUILT` / `PARTLY BUILT & UNWIRED`
- Header sub-lines: `ON main — GIT + NOTEBOOK` / `WRITTEN SPEC + BUILD ORDER` / `CODE EXISTS, NO CALLER`
- Column A rows (line 1 / line 2):
  - `Experiment/plate Phase 0 — data-model spine` / `session/experiment.py · notebook 2026-07-20`
  - `Phase 1 — container + guarded active-well swap` / `app/well_swap.py · notebook 2026-07-20`
  - `Phase 2 — Experiment tab wired into main()` / `app/experiment_panel.py · notebook 2026-07-20`
  - `Canonical staleness signature (BuildRecipe)` / `analysis/build_recipe.py · commit 678a1d7`
  - `Optimal Sensor Placement, phases 1–2` / `analysis/field_reconstruction.py · notebook 2026-07-19`
  - `Ask tab — equivalence (TOST) + nuclear vs cytoplasm` / `analysis/ask_panel.py · notebook 2026-07-18`
- Column B rows:
  - `ML tab — virtual-staining model dev / eval / registry` / `2026-07-15-ml-tab-design.md · 298 lines, 17 §, 6-step build order`
  - `Modular analysis surface + statistics advisor` / `plate-architecture-design.md §9–§10`
  - `Color library — variable → scheme registry` / `plate-architecture-design.md §8`
  - `Timeline / event model` / `plate-architecture-design.md §5`
  - `Cross-plate Project level` / `program-plan §B "later" · depends on Phase 1`
  - `Phase 5 — deep models + virtual-staining panel` / `program-plan §B · "gated, not scheduled"` + gate diamond `≥3 batches?`
- Column C rows:
  - `Zarr session format — SCHEMA_VERSION = 1` / `session/session_zarr.py · zero production callers`
  - `Shape clustering, phases 3–5 (tab is a viewer)` / `shape-clustering-STATUS.md · no grouping-variable path`
  - `Band-score axes — built, reviewed, NOT merged` / `feat/band-score-axes · 17 commits · SHELVED banner`
  - `M4 art-persistence cache — DEFERRED, not cancelled` / `m4-swap-cost-and-rescope.md · guards G1–G8 pre-recorded`
  - `Phase-1 M3 — on-disk plate index` / `phase2-experiment-tab-plan.md · app bootstraps 1 well`
- Footnote (under B–C): `Phase 5's trigger is written as "≥N cells across ≥3 batches" — N is literally N in the source: [PLACEHOLDER — presenter to supply]. Stats-semantics E1–E4 sit behind a human gate (ARCH_BACKLOG.md §E) because they move published numbers. Paused / deferred / shelved items get their own register figure.`
- Provenance strip (under A): `src/ on 2026-07-21: 133 non-test modules · 136 test files · CI ceiling MAX_FN_LINES = 796 (test_codebase_metrics.py:17)` and `Total passing tests: [PLACEHOLDER — presenter to supply]`
- Takeaway: `Everything not built is a written, reviewed specification with a build order — not an ambition.`

**Deliberately omitted**

- Percentages or a "% complete" bar — the row set is not exhaustive, so any fraction would be a fabricated denominator.
- Dates and commit hashes inside the row blocks beyond the one hash (`678a1d7`) that is a row's only unique identifier — timestamps belong in the deck footer.
- Arrows between columns — dependency and build order are F102's job; drawing them here would double the object count and the takeaway.
- The locator inset — Planning figures carry none; the space stays empty by system rule.
- `PROBLEM` crimson anywhere — "unwired" and "deferred" are scheduling states, not defects, and crimson would read as a bug report.
- Test counts per feature (except shape clustering's ~150, which is quoted from its own STATUS doc) — there is no single authoritative current total in the repo.

**Data / assets needed**

Fully schematic; no imagery, no plotted data. Every string is transcribed from files already verified read-only in this repo:
`RESEARCH_NOTEBOOK.md` (2026-07-20 and 2026-07-19 entries) · `docs/superpowers/specs/2026-07-15-ml-tab-design.md` · `docs/superpowers/specs/2026-07-14-experiment-plate-architecture-design.md` · `docs/superpowers/specs/2026-07-19-shape-clustering-STATUS.md` · `docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md` · `docs/superpowers/specs/2026-07-20-m4-swap-cost-measurement-and-rescope.md` · `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md` · `docs/superpowers/plans/2026-07-20-phase2-experiment-tab-plan.md` · `docs/planning/ARCH_BACKLOG.md` · `src/test_codebase_metrics.py:17`.
Presenter must supply two things before the talk: (1) a live total test count from `pytest --collect-only`, and (2) whether to name a concrete `N` in the Phase-5 gate or leave it as written. Both are drawn as `[PLACEHOLDER — presenter to supply]` until supplied.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide, white `#FFFFFF`, Inter type, no shadows, no icons, no 3D. Top-left title at 28 pt/600 `#1F2937`: "Built, specified, or paused: a status board for the whole platform"; right-aligned "PLANNING" and above it "F103" in 13 pt mono `#5B6572`. Below, three equal columns 3.88 in wide with 0.30 in gutters, no outer boxes. Column headers in 20 pt/600 caps `#1F2937`: "BUILT & MERGED", "SPECIFIED, NOT BUILT", "PARTLY BUILT & UNWIRED", each over a 13 pt `#5B6572` sub-line and a 4 px status stripe. Under each header, a stack of rectangles 3.88 × 0.64 in (6, 6 and 5), fill `#F5F7FA`, 1 px border `#C7CDD6`, 0.09 in apart; inside each, a 16 pt/500 `#1F2937` feature name over a 13 pt JetBrains Mono `#5B6572` file path. Every block carries a 4 px bottom stripe: solid `#46618C` in column one, vertical-hatched `#98A1AC` in column two, flat 50 %-opacity `#BFC6CF` in column three. Add one small outlined diamond labelled "≥3 batches?" on the last row of column two. Bottom: a full-width strip with a 3 px `#46618C` left rule and 20 pt/600 text: "Everything not built is a written, reviewed specification with a build order — not an ambition."

---

> **REVISION: MERGE→F103** — Status board, dependency gating, paused register and the one paused subsystem are four views of one table. Rebuild as a matrix so it stops being bullets in a box.

### F104 — The program as a dependency graph: what is gated on what

**Section:** Planning · **Priority:** core · **Type:** Directed dependency graph / critical path with per-node status shading (DONE / IN PROGRESS / QUEUED / GATED)

**Why this figure exists**
The obvious committee question after a software-heavy talk is "so where is the ML?" — and the honest answer is structural, not apologetic: the ML tab sits three phases downstream of the data-model spine, and the deep-learning phase is gated on acquiring more biological batches rather than on engineering hours. Without this figure the presenter reports a build order; with it he justifies one, because the order was written down in `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md` §B *before* any of it was built and the phases landed against it. The per-node status shading is what makes the claim auditable — each state is checkable against `main` in one command (does `src/raman/analysis/ml/` exist? it does not). It also pre-empts the worst misreading, that the deep models were dropped for lack of skill or time, when the plan states they are "gated, not scheduled" behind a data trigger the lab has not yet met.

**The one takeaway**
*One declared critical path — 0 → 1 → 3 → 4 → 5 — with the UI as a parallel branch and the deep-learning phase gated on batches, not on engineering time.*

**What it must show**

- **The verbatim critical-path claim**, source `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md:182-184`: "Critical path: 0 → 1 → 3 → 4 → 5. Phase 2 is a parallel branch off Phase 1. Phase 4 **cannot** parallelize with Phase 3 (it consumes Phase 3's variable-picker/`ctx`) unless that shared contract is pulled into Phase 1."
- **Six nodes + one stub, with the plan's own dependency column** (same file, table at lines 186–194):
  - **Phase 0 · Foundations & prerequisites** — depends on: — · **DONE**. Verified on `main`: `src/raman/app/mode_wiring.py`, `src/raman/analysis/batch_grouping.py` and the per-cell spine in `src/raman/session/raman_dataset.py` all exist.
  - **Phase 1 · Experiment/plate data-model spine** — depends on: 0 · **IN PROGRESS**. `src/raman/session/experiment.py` + `src/raman/app/well_swap.py` exist (M1 container + M2 active-well swap merged); M3 on-disk plate index still queued (`docs/superpowers/plans/2026-07-20-phase2-experiment-tab-plan.md:109-110`, risk R2: "no plate persistence yet → bootstrap 1-well via `import_legacy_session`; multi-well plate authoring waits for M3"); M4 art-persistence cache "DEFERRED, not cancelled" (`docs/superpowers/specs/2026-07-20-m4-swap-cost-measurement-and-rescope.md:41`).
  - **Phase 2 · Experiment tab UI** — depends on: 1 · **DONE**, and explicitly *off* the critical path. Verified: `src/raman/app/experiment_panel.py` exists; menubar now reads File · Experiment · Targeting Setup · Explore · Results.
  - **Phase 3 · Modular analysis surface + stats advisor** — depends on: 1 · **QUEUED**. Verified: no advisor / variable-picker module exists under `src/raman/analysis/`.
  - **Phase 4 · ML tab foundation** (classical zoo, split choke-point, registry, data-sufficiency) — depends on: 0, 1, 3 · **QUEUED**. Verified: `src/raman/analysis/ml/` **does not exist**.
  - **Phase 5 · ML deep models + virtual staining** — depends on: 4, 0 (A8) · **GATED**.
  - **later · Cross-plate Project level** — depends on: 1 · **QUEUED** (small stub, droppable if the canvas is tight).
- **The gate, as a gate** (program plan lines 196–199): trigger = "≥N cells across ≥3 batches AND the classical zoo has plateaued on honest CV." Reject arm consequence, verbatim-compressed: "implement + within-batch sanity + N-invariance/augmentation tests only; defer HPO and any cross-batch claim."
- **`N` is literally `N` in the source** — draw as `[PLACEHOLDER — presenter to supply]`, never as a number.
- **The state of the gate today: 1 batch.** `docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md` Part 0 item 3a: "leave production `batch_id` = the single `"batch0"` (the *correct* one-batch state for the current single-prep data)". Batch roadmap target (item 3): "≥2 independent batches (independent prep/acquisition runs — *not* extra wells on one plate) to unlock honest leave-one-batch-out."
- **CORRECTION to the supplied research material:** the note that the program "was assessed as unstarted only 5 days earlier" is wrong. `2026-07-20-plate-plan-codebase-review.md` (Part I item 6, "Phase 0 is essentially unstarted") is dated **2026-07-20** and signed off the same day; `git log --date=short` puts every Phase-0/1/2 merge (`da6bad1` … `eb40b80`) on **2026-07-20** as well. The correct statement is: reviewed as unstarted and Phases 0–2 merged **on the same day**.

**Layout**

Single panel, no sub-panels. Canvas 13.333 × 7.5 in; title band, body 1.30–6.55 in, takeaway strip from 6.65 in. Planning section → **no locator inset**; the bottom-right 2.60 × 0.52 in stays empty.

Reading order is strictly left → right along one horizontal spine, with a single fan at position two.

- **Spine (y-centre 3.55 in, boxes 1.10 in tall):** `Phase 0` x 0.55–2.45 → `Phase 1` x 2.77–4.67 → `Phase 3` x 4.99–6.89 → `Phase 4` x 7.21–9.11 → **gate diamond** 0.60 in across, centre x 9.70 → `Phase 5` x 10.30–12.78 (wider, it carries the gate consequence). Arrow gaps of 0.32 in carry the causality arrows.
- **Above the spine:** `Phase 2 · Experiment tab UI`, 1.90 × 1.10 in, x 4.99–6.89, top 1.55 in — sitting directly over Phase 3, reached by an orthogonal elbow arrow rising from Phase 1's top edge. Its horizontal offset from the spine is the whole point: it is downstream of 1 but not upstream of anything.
- **Below the spine:** `later · Cross-plate Project level`, 1.90 × 0.72 in, x 4.99–6.89, top 4.85 in, reached by a matching elbow from Phase 1's bottom edge. Phase 1 therefore has three outbound arrows and is visually the hub.
- **Above the spine at the left margin, y ≈ 2.80 in:** the line `CRITICAL PATH  0 → 1 → 3 → 4 → 5` in LABEL caps, +40/1000 letterspacing.
- **Gate cluster (x 9.20–10.20, y 3.00–5.60):** diamond on the spine; its full trigger text as a two-line ANNOTATION caption directly beneath at y 4.35; the reject arm dropping to y 5.30 with its consequence text; the "today" chip at y 5.75.
- **Bottom-left, y ≈ 6.25 in:** one ANNOTATION provenance line.
- Approximate canvas share: spine + gate ≈ 55 %, Phase 2 branch ≈ 12 %, later-stub ≈ 6 %, gate captions ≈ 15 %, title + takeaway + provenance ≈ 12 %.

Each phase box is an **architecture layer-block** (§6.11): `PANEL` `#F5F7FA` fill, 1 px `RULE` `#C7CDD6` border, 4 px left accent bar, phase name in LABEL, one-line role in ANNOTATION, `depends on:` line in ANNOTATION mono, module basenames in JetBrains Mono, a 4 px BUILD-STATUS stripe along the bottom edge, and the status word in ANNOTATION caps at the bottom-right of the block.

**Color & style application**

- `PANEL` `#F5F7FA` fill and `RULE` `#C7CDD6` hairline for every block; `INK` `#1F2937` for type and for the five critical-path causality arrows (2 px, solid, filled triangular heads, §6.7); `INK-2` `#5B6572` for the two branch arrows (1.5 px, open 30° V-heads), all dependency lines, captions and the provenance footnote.
- **Left accent bars encode code layer:** `SOFTWARE` `#46618C` on Phases 0, 1, 3, 4, 5 and the `later` stub (pure / Qt-free subsystems); `UI-LAYER` `#EDD9CE` fill with a 1.5 px `HUMAN` `#A8623C` stroke on **Phase 2 only** — the Experiment tab is the one Qt-bound node, and the hue difference doubles as the "this is the parallel branch" cue.
- **BUILD-STATUS stripe encodes progress (§6.11 mapping, redundant with the printed status word):** DONE = solid `SOFTWARE` `#46618C` · IN PROGRESS = `NEUTRAL-2` `#BFC6CF` at 50 % · QUEUED = vertical-hatched `NEUTRAL-3` `#98A1AC` (vertical hatch = planned/not-built, §3) · GATED = dotted `NEUTRAL-3` `#98A1AC`.
- **Gate** per §6.10: `GATE` diamond, `INK` outline, `PANEL` fill; pass arm right, solid `INK`, label `PASS`; reject arm down, 2 px `PROBLEM` `#C0392B` dashed (`4,3`) with a `✕` at its midpoint.
- No `RAMAN-532`, no `FL1`/`FL2`, no `CELL-EDGE`, no `NUCLEUS`, no `SIG` anywhere — this figure has no physical or statistical marks, so crimson never sits beside green and the §3 deuteranopia conflict cannot arise. Motifs reused: architecture layer-block (§6.11), gate/reject diamond (§6.10), causality vs dataflow arrows (§6.7).
- Dark variant: swap base tokens to the dark column, `SOFTWARE` → `#7C9BC9`, `HUMAN` → `#D08A62`, `PROBLEM` → `#E8695B`; hatch, dash and geometry identical.

**Annotations & callouts**

- Title: `The program as a dependency graph: what is gated on what` · section tag `PLANNING` · figure id `F104`
- Above spine: `CRITICAL PATH  0 → 1 → 3 → 4 → 5`
- Phase 0 block: `PHASE 0 · Foundations & prerequisites` / `depends on: —` / `mode_wiring.py · batch_grouping.py · raman_dataset.py` / `DONE`
- Phase 1 block: `PHASE 1 · Experiment/plate data-model spine` / `depends on: 0` / `experiment.py · well_swap.py` / `M1 container + M2 active-well swap merged · M3 plate index queued · M4 art cache deferred` / `IN PROGRESS`
- Phase 2 block: `PHASE 2 · Experiment tab UI — plate widget, metadata` / `depends on: 1` / `experiment_panel.py` / `parallel branch — not on the critical path` / `DONE`
- Phase 3 block: `PHASE 3 · Modular analysis surface + stats advisor` / `depends on: 1` / `group_stats_panel.py · ask_panel.py · analysis_ingest.py` / `QUEUED`
- Arrow 3 → 4: `consumes Phase 3's variable-picker / ctx contract`
- Phase 4 block: `PHASE 4 · ML tab foundation — classical zoo, split choke-point, data-sufficiency` / `depends on: 0, 1, 3` / `analysis/ml/ does not exist` / `QUEUED`
- Gate diamond: `≥3 batches?` · caption beneath: `Trigger: ≥[PLACEHOLDER — presenter to supply] cells across ≥3 batches AND the classical zoo has plateaued on honest CV.`
- Pass arm: `PASS` · Reject arm: `REJECT → implement + within-batch sanity + N-invariance tests only; defer HPO and any cross-batch claim`
- Chip beneath the gate: `Batches available today: 1 (n batches) — production batch_id = "batch0"`
- Phase 5 block: `PHASE 5 · ML deep models + virtual staining` / `depends on: 4, 0 (A8)` / `gated on data, not scheduled` / `GATED`
- Stub: `LATER · Cross-plate Project level` / `depends on: 1` / `QUEUED`
- Provenance footnote (bottom-left): `Phase order and dependencies quoted from the program plan §B (2026-07-15). Status verified against main, 2026-07-21.`

**Deliberately omitted**

- The Phase 5 → Phase 0 (A8) back-dependency **arc** — it would cross four boxes; the dependency is stated as text inside the Phase 5 block instead.
- A status legend key — every block already prints its status word, so a key would restate a direct label (§7).
- Phase 0's A0–A13 blocker list and the full Phase-1 M1–M4 milestone tree — only the M-level status that changes Phase 1's colour is shown.
- Commit hashes and dates inside the boxes — they live in the one provenance footnote (§7).
- The locator inset — Planning figures carry none (§5); the space stays empty.

**Data / assets needed**

Fully schematic — no plot data, no screenshot. The presenter must supply exactly one value: the cell count `N` in the Phase-5 trigger, which is left literally as `N` in `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md:197`. Source documents to re-check before presenting, all repo-relative: `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md` (§B, lines 180–201), `docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md` (Part 0 item 3/3a, Part I item 6), `docs/superpowers/specs/2026-07-20-m4-swap-cost-measurement-and-rescope.md` (§2), `docs/superpowers/plans/2026-07-20-phase2-experiment-tab-plan.md` (risk R2). Status is re-verifiable in seconds: `ls src/raman/analysis/ml` (absent → Phase 4 QUEUED), `ls src/raman/session/experiment.py src/raman/app/experiment_panel.py` (present → Phases 1–2 landed). If Phase 3 starts after 2026-07-21, its stripe must be re-shaded before the talk.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in light-background (`#FFFFFF`) directed dependency graph in Inter, no 3D, no shadows, no gradients, no icons. Title top-left 28 pt: "The program as a dependency graph: what is gated on what"; "PLANNING" and "F104" top-right in 13 pt `#5B6572`. One horizontal spine of five rectangles (fill `#F5F7FA`, 1 px border `#C7CDD6`, 4 px left accent bar `#46618C`, 16 pt name, 13 pt subtitle) left to right: "PHASE 0 · Foundations", "PHASE 1 · Experiment/plate data-model spine", "PHASE 3 · Modular analysis surface + stats advisor", "PHASE 4 · ML tab foundation", then a 0.6 in diamond (outline `#1F2937`, fill `#F5F7FA`) reading "≥3 batches?", then "PHASE 5 · ML deep models + virtual staining". Connect them with 2 px solid `#1F2937` arrows with filled triangular heads. Above Phase 3, offset upward, place "PHASE 2 · Experiment tab UI" with accent fill `#EDD9CE` and stroke `#A8623C`, linked by a thin `#5B6572` elbow arrow from Phase 1; below Phase 1 a small "LATER · Cross-plate Project level" box on a second `#5B6572` elbow. Give each box a 4 px bottom stripe and a 13 pt caps status word: Phases 0 and 2 solid `#46618C` "DONE"; Phase 1 `#BFC6CF` "IN PROGRESS"; Phases 3, 4 and LATER vertical-hatched `#98A1AC` "QUEUED"; Phase 5 dotted `#98A1AC` "GATED". From the diamond, a solid arrow right labelled "PASS" and a dashed 2 px `#C0392B` arrow downward with an ✕ labelled "REJECT → within-batch sanity tests only; no cross-batch claim". Beneath it print "Batches available today: 1 (n batches)". Add a 13 pt line "CRITICAL PATH 0 → 1 → 3 → 4 → 5" above the spine at the left margin. Bottom full-width takeaway strip with a 3 px `#46618C` left rule, 20 pt: "One declared critical path, with the UI as a parallel branch and the deep-learning phase gated on batches, not engineering time."

---

> **REVISION: MERGE→F21** — F105's visit-vs-prep orthogonality is the rule F21's three clocks exist to enforce; alone it is an abstraction with no picture.

### F105 — Is a batch a measurement visit or a biological prep?

**Section:** Planning · **Priority:** supporting · **Type:** Concept diagram: identity hierarchy (Project→Plate→Well/Sample→Cell→Point) with round_id and batch_id drawn as orthogonal overlays, plus a decision box giving the accepted rule and the forbidden mapping

**Why this figure exists**

Every committee member who hears "leave-one-batch-out cross-validation" silently asks *what is a batch here?* — and in this experiment the honest answer is not obvious, because the same coverslip is deliberately re-mounted and re-measured on later days (the re-acquisition feature). The planning documents escalated exactly this as the single fork the reviewers could not resolve: `docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md` Part III is titled "The one decision that needs Herb (a genuine scientific fork)" and states that "honest LOBO," the `n_batches==1` refusal, "and every cross-sample claim rest on the batch definition." Without this slide the presenter cannot explain why re-measuring 200 cells on a second day does *not* double the replicate count, and a sceptical statistician will assume it did. It is also the slide that pre-empts the worst possible reading of the plate architecture — that 24 wells means n = 24 independent replicates.

**The one takeaway**

*Measurement visits and biological preps are orthogonal grouping axes; conflating them would manufacture fake independent replicates, so `batch_id` is derived from and validated against the prep event, and the split refuses to call a single-batch result generalization.*

**What it must show**

- **The identity hierarchy, verbatim** from `docs/superpowers/specs/2026-07-14-experiment-plate-architecture-design.md` §3: `Project` (most senior; contains N experiments — references, not copies) → `Experiment` (one 24-well plate; up to 24 samples) → `Sample` (one well; many cells) → `Cell` (one segmented cell; N point spectra) → `Point` (one Raman spectrum + its own sub-measures).
- **The composite key** `(experiment_id, well_id, cell_id)`, with `experiment_id` a stable UUID stamped into the experiment file, not the filename (§3.1). Points inherit their cell's key plus a sub-index.
- **Overlay 1 — `round_id` = a measurement visit.** "A day the coverslip went on the scope"; lives *below* well (repeated visits to the same glued coverslip). Backed in shipped code by `AcquisitionSession(session_id, acq_date, measured_cell_ids, …)` in `src/raman/core/acquisition_session.py:21–34`, where `acq_date` is the **operator-confirmed ISO date**; `round_of_cell()` enforces one-cell-one-round. Surfaced as a per-cell obs column at `src/raman/session/raman_dataset.py:53`. *(Correction to the source note: the review cited "raman_dataset.py:47,57" — after the package migration the file is `src/raman/session/raman_dataset.py` and `round_id` is line 53, `batch_id` line 54.)*
- **Overlay 2 — `batch_id` = a biological prep / operator run**, "the unit across which biological/technical variation is NOT controlled" (§3.1). Cuts *across* wells, so **well ≠ batch and plate ≠ batch in general**.
- **Why they do not nest** (verbatim, review Part III): "A re-acquisition round is a different day → almost always a different *measurement* session, but **not necessarily** a different biological *batch* (same prep imaged across days). Conversely, two wells from different preps seeded the same day are different batches that could share an `acq_date`."
- **The accepted rule** (Herb, 2026-07-20): treat `batch_id` as "a coarser grouping **derived from, and validated against, `AcquisitionSession.acq_date` + the Seed/prep event — not a free-typed parallel column**." The governed split reads the **coarsest available grouping**: `batch_id` when present, else `session_id`/`round_id` — and the advisor **labels which it used**: `cross-day measurement reproducibility` vs `cross-batch biological generalization`.
- **The forbidden mapping** (hard migration rule): an existing multi-round session becomes **one well with multiple rounds/batches — never round→well**, because "mapping rounds to wells would turn re-acquisition of the *same* cells into fake 'different samples', inflating n and faking generalization."
- **Today's honest state, from code:** `derive_batch_id(round_id, sessions)` lives in `src/raman/analysis/batch_grouping.py` and is stamped at the single ingest choke-point `analysis_ingest.build_art_from_merged` (`src/raman/analysis/analysis_ingest.py:120–124`). The running app passes `sessions=None` (`src/raman/analysis/build_recipe.py:259`), so production `batch_id` is uniformly `"batch0"` (`LEGACY_BATCH`, `batch_grouping.py:19`), and `n_batches()` excludes that undated sentinel — **0 identified batches today** (`batch_grouping.py:44–54`). Verified by reading the code, not assumed.
- **The refusal is constructive:** "the split choke-point refuses only the *generalization label* at `n_batches==1` and still shows the within-batch value, loudly labeled 'within-batch / optimistic'" (review Part 0 item 3).
- **One doctrine, two surfaces:** program-plan gap 20 requires the stats advisor to apply the same batch-awareness as ML — "when compared wells share one `batch_id`, warn a 'population/generalizable' claim is single-batch."
- **Build status (must be visible):** the `batch_id` column + derivation are **BUILT** (Phase 0, merged to main 2026-07-20); the Seed/prep event, the governed split choke-point and the advisor labels are **SPECIFIED, NOT BUILT**.
- **Roadmap target:** "≥2 independent batches (independent prep/acquisition runs — *not* extra wells on one plate)" to unlock honest LOBO (review Part 0 item 3). The date and identity of that second prep is `[PLACEHOLDER — presenter to supply]`.

**Layout**

Two panels, 7 + 5 columns, no locator inset (Planning section — that corner stays empty). Body runs y = 1.30–6.55 in.

**Panel A (left, x 0.55→7.50 in, ~57 % of body width) — "The hierarchy nests. The grouping axes do not."** A five-rung indented ladder occupying the panel's left two thirds, read top→bottom, each rung a 0.52 in-tall bar, each indented 0.34 in further right than the one above and correspondingly shorter, so containment reads as a staircase:
`Project` · `Experiment — one 24-well plate` · `Sample — one well` · `Cell` · `Point`. Each rung carries its id in JetBrains Mono at LABEL size on the right of the bar (`experiment_id (UUID)`, `well_id "A1"`, `cell_id`, `sub-index`); the `Cell` rung carries a 0.30 in cell glyph at its left edge, the `Point` rung a 0.14 in laser-spot disk marked `not to scale`. Below the ladder, one mono caption line: `(experiment_id, well_id, cell_id)`.
Crossing this ladder, the two overlays drawn at literal right angles: a **vertical bracket** hugging the ladder's right edge, spanning only the `Sample`→`Cell` rungs, labelled `round_id`; and a **horizontal bar** running the full panel width straight through the `Sample` rung and out past both ends, labelled `batch_id`. They visibly cross. Nothing else is in Panel A.

**Panel B (right, x 7.80→12.78 in, ~43 %) — stacked, two blocks.**
*B-top (upper 40 % of panel height): "Why they do not nest."* A 2 × 2 matrix, columns = `acq_date: Day 1 | Day 2`, rows = `Prep 1 | Prep 2`. Three cells occupied by small 0.22 in well circles. Row 1 has a circle in both columns → right-side caption `one prep, two days = 1 batch, 2 rounds`. Column 1 has a second circle in row 2 → below-caption `two preps, one day = 2 batches, 1 acq_date`. Empty fourth cell stays empty.
*B-bottom (lower 60 %): the decision box.* A `PANEL`-filled block, 1 px `RULE` border, containing in reading order: (1) a FIX chip `✓ ACCEPTED · 2026-07-20`; (2) the rule sentence; (3) two side-by-side outcome labels for what the split reports; (4) a struck-out `round → well` arrow with its reason. A single full-width status strip sits at the very bottom of the body, spanning both panels, carrying today's state.

Reading order: ladder (A) → the crossing overlays (A) → the 2×2 (B-top) → the accepted rule (B-bottom) → the forbidden arrow → the status strip. Eight primary objects total.

**Color & style application**

- Hierarchy rungs: `PANEL` `#F5F7FA` fill, 1 px `RULE` `#C7CDD6` border, `INK` `#1F2937` text. The ladder is deliberately neutral — the hierarchy is not the argument, the overlays are.
- `round_id` overlay (vertical bracket, its label, and the `cross-day measurement reproducibility` outcome label): `INSTRUMENT` `#3A3F45` — a measurement visit is an instrument-side event. Bracket at 2 px; lane-style 12 % tint behind its label only.
- `batch_id` overlay (horizontal bar, its label, the `Prep` row headers of the 2×2, and the `cross-batch biological generalization` outcome label): `HUMAN` `#A8623C` — a biological prep is a bench event. Bar drawn as a 12 % `HUMAN` tint band with a 1.5 px `HUMAN` top and bottom edge, so it reads as crossing *behind* the ladder rungs.
- The crossing itself is the whole point: the two overlays are the only two saturated objects in Panel A and they are perpendicular. Redundant encoding = orientation + hue + direct label.
- Accepted rule: `FIX` `#0F766E` chip with a white `✓`, per motif §6.9.
- Forbidden mapping: 2 px `PROBLEM` `#C0392B` **dashed** arrow with a `✕` at its midpoint and the reason in ANNOTATION `PROBLEM`, per motif §6.7. It is a struck-out path, never a sibling shape of anything green.
- Well circles in the 2×2: `BF` stroke `#8C9196` on `#E9EBEE` fill — they are physical coverslips/wells, not data marks.
- Motifs reused: cell glyph (§6.1, `CELL-EDGE` `#E8B10A` 2 px stroke), laser-spot glyph (§6.3, `RAMAN-532` `#17A81A` filled disk with `PAPER` halo), fix badge (§6.9), problem/forbidden arrow (§6.7), build-status stripe wording (§6.11) as two ANNOTATION caps chips: `BUILT` and `SPECIFIED, NOT BUILT`.
- Status strip text in `INK-2` `#5B6572`; takeaway strip left rule 3 px `FIX` `#0F766E`.
- Dark variant: `#8B949E` (instrument), `#D08A62` (human), `#31A79D` (fix), `#E8695B` (problem), on `#12161B` paper. Geometry, dashes and labels identical.

**Annotations & callouts**

- Title: `Is a batch a measurement visit or a biological prep?` · section tag `PLANNING` · figure id `F105`.
- Panel A head: `The hierarchy nests. The grouping axes do not.`
- Ladder rungs: `Project` / `Experiment — one 24-well plate` / `Sample — one well` / `Cell` / `Point` ; right-hand mono ids `experiment_id (UUID)` · `well_id "A1"` · `cell_id` · `sub-index` ; caption `(experiment_id, well_id, cell_id)`.
- Vertical overlay label: `round_id — a measurement visit` / second line: `a day the coverslip went on the scope; lives BELOW well` / third line ANNOTATION mono: `AcquisitionSession.acq_date (operator-confirmed, ISO)`.
- Horizontal overlay label: `batch_id — a biological prep` / `the unit across which biology and technique vary; cuts ACROSS wells` / mono: `analysis/batch_grouping.py · derive_batch_id()`.
- Panel B head: `Why they do not nest`
- 2×2 headers: `Day 1` `Day 2` (column, ANNOTATION) · `Prep 1` `Prep 2` (row).
- 2×2 captions: `one prep, two days = 1 batch, 2 rounds` · `two preps, one day = 2 batches, 1 acq_date`.
- Decision box: chip `✓ ACCEPTED · 2026-07-20` ; rule `batch_id is DERIVED from and validated against acq_date + the Seed/prep event — never free-typed.` ; `The split reads the coarsest available grouping and says which:` ; two labels `cross-day measurement reproducibility` and `cross-batch biological generalization`.
- Forbidden arrow: label `round → well` with `✕` ; reason `Makes re-measuring the SAME cells look like different samples — inflates n, fakes generalization.`
- Status chips: `BUILT — batch_id column + derivation (Phase 0)` · `SPECIFIED, NOT BUILT — Seed/prep event · split choke-point · advisor label`.
- Bottom status strip: `Today: production batch_id = "batch0" for every cell (sessions=None), so n_batches() = 0 — LOBO cannot run. The refusal is constructive: the within-batch value is still shown, labelled "within-batch / optimistic." Target: ≥2 independent preps — not extra wells. Second prep: [PLACEHOLDER — presenter to supply]`
- Takeaway strip: `Visits and preps are different axes — batch_id is derived from the prep, so one batch can never be called generalization.`

**Deliberately omitted**

- The 24-well plate drawing — the plate is one rung here, not the subject.
- The `sample_meta` / metadata-column machinery — a different figure's argument.
- Nested HPO, fold rotation and every other LOBO mechanic — this figure defines the grouping, not the CV loop.
- `gate_group`, `round_filter.py`, `storage_qc.py` and the rest of the round-aware surface — supporting code, not the fork.
- Cell counts per round or per well — no verified per-batch n exists, and an unlabelled number would be worse than none.

**Data / assets needed**

None — fully schematic; every string is quoted from the repo. The presenter must supply only one thing: the planned date/identity of the second independent prep for the status strip, currently `[PLACEHOLDER — presenter to supply]`. Verification sources if challenged: `docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md` (Part 0 item 3/3a, Part I row 2, Part III), `docs/superpowers/specs/2026-07-14-experiment-plate-architecture-design.md` §3/§3.1/§10.2, `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md` gap 20, `docs/superpowers/specs/2026-07-15-ml-tab-design.md:110–114`, `src/raman/analysis/batch_grouping.py`, `src/raman/core/acquisition_session.py`, `src/raman/analysis/analysis_ingest.py:120–124`, `src/raman/analysis/build_recipe.py:259`, `RESEARCH_NOTEBOOK.md` 2026-07-20 Phase-0 entry.

**Prompt for a graphics AI**

Flat 16:9 vector diagram, white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left "Is a batch a measurement visit or a biological prep?"; "PLANNING" and "F105" top-right in grey `#5B6572`. Left 57 %: a five-rung indented staircase of light-grey `#F5F7FA` bars with `#C7CDD6` hairline borders, labelled top to bottom Project / Experiment — one 24-well plate / Sample — one well / Cell / Point, each indented further right, with monospace ids at their right ends. A dark-grey `#3A3F45` vertical bracket hugs the staircase spanning the Sample and Cell rungs, labelled "round_id — a measurement visit". A rust `#A8623C` horizontal tint band runs the full width straight through the Sample rung, labelled "batch_id — a biological prep"; the two overlays visibly cross at right angles. Right 43 %: a small 2×2 grid (columns Day 1 / Day 2, rows Prep 1 / Prep 2) with three grey `#8C9196` circles, captioned "1 batch, 2 rounds" and "2 batches, 1 acq_date"; beneath it a decision box with a teal `#0F766E` "✓ ACCEPTED · 2026-07-20" chip and a dashed crimson `#C0392B` arrow struck with "✕" labelled "round → well". Bottom: a one-line takeaway strip with a teal left rule.

---

### F106 — The outer loop: every result names the next acquisition

**Section:** Planning · **Priority:** core · **Type:** Closed 4-node loop (Design→Acquire→Analyze→Decide) with three labelled return arrows, each carrying one worked example as a caption

**Why this figure exists**
Every preceding figure in the deck ends at a result — a curve, a p-value, an AUC. The question left in the committee's head is "and then what?", because a platform that only produces results is a measurement service, not a research engine. This figure answers it with the three distinct things a result is allowed to do to the next acquisition: change the sampling budget, change what is measured, or refuse to certify anything and demand more material. It is the only figure in the deck where a *failure* is the load-bearing evidence: the band-score axes were fully built (17 commits, 1,828 tests green), hit a pre-registered biological gate, failed it, and were never merged — which is the single strongest proof on offer that the feedback arrows are real and not drawn for the slide. Without it a presenter is left asserting "the platform is self-correcting"; with it they can point at a killed feature, a config file written before the data existed, and a specified refusal, and let the audience conclude it.

**The one takeaway**
*A result is not an end state — it comes back as a budget, a redesigned measurement, or a refusal to certify.*

**What it must show**

Four loop nodes (top row, left→right), each with one machine-string subtitle:

- **DESIGN** — "Pre-register the analysis in config before any data exists." Source: `configs/config.yaml`, block `field_reconstruction:` header comment reads verbatim *"These are the PRE-REGISTERED decisions, fixed BEFORE any real data."*
- **ACQUIRE** — "WITec confocal Raman, 532 nm; one dense mask-clipped grid per cell." Source: `configs/config.yaml → targeting.sensor_placement`: `grid_spacing_um: 3.0`, `grid_edge_margin_um: 1.5`, `lattice: "hex"`, `max_cells: 40`. Spacing must stay above the laser-spot diameter (1.22·λ/NA ≈ 1.3 µm at 532 nm / NA 0.5); the panel warns below ≈2× the spot.
- **ANALYZE** — "Krige held-out points; test under dependence." Source: `src/raman/analysis/field_reconstruction.py` (functions `run_field_reconstruction`, `accuracy_curve_for_cell`, `plateau_fit_cell`, `loco_length_scales`), `src/raman/analysis/group_stats.py`.
- **DECIDE** — "Is this good enough to act on?" — a gate, not a report.

Three return arrows, DECIDE → DESIGN, each a lane with its own build status:

- **Return 1 — CHANGE THE BUDGET. Status: BUILT (merged to main 2026-07-19).** One dense acquisition per cell answers "how many points per cell?" for every *future* cell, because sparse budgets N are **simulated by hiding measured points**. Pre-registered knobs, all verified in `configs/config.yaml → field_reconstruction:` — krigeable target = first 3 pooled-PCA scores (`pca_components: 3`) plus the CH-stretch band (centre 2900 cm⁻¹, half-width 80 cm⁻¹); kernel = ConstantKernel·Matern(ν=1.5)+WhiteKernel (`matern_nu: 1.5`); N swept 1–15 (`n_min: 1`, `n_max: 15`) with deliverable rows at N ∈ {1, 3, 5, 8, 10, 15}; knee = smallest N with R²(N) ≥ 0.95·A, A the fitted asymptote of R²(N) = A(1−e^(−N/τ)) (`plateau_frac: 0.95`); bootstrap = 2,000 resamples **across cells**, the cell being the unit of replication (`bootstrap_n: 2000`, `seed: 42`); a cell with fewer than 15 held-out points at the top N is **skipped and counted** (`min_heldout: 15`), never scored on an inadequate grid. **The measured knee on real dense-grid data is [PLACEHOLDER — presenter to supply]** — verified in this repo: the engine's 30 co-located tests run on a *synthetic* fixture (mean R² ≈ 0.97 by N = 15), and no real dense-grid acquisition has been scored yet (RESEARCH_NOTEBOOK.md 2026-07-19, "Optimal Sensor Placement, Phase 2").
- **Return 2 — CHANGE THE MEASUREMENT. Status: BUILT, RUN, AND IT KILLED THE FEATURE (2026-07-19).** The band-score-axes spec §6 pre-registered a biological positive control: the nucleic-acid-associated score must be **higher** in nuclear than in cytoplasmic points of the same cell, or the axes ship disabled or not at all. Measured, on **259 paired cells** (1,785 cells excluded as single-region; 400 nuclear vs 4,839 cytoplasm points): **Δ(nuclear − cytoplasm) = −0.005435** score units (L2-normalised, unitless), 95 % CI **[−0.00610, −0.00473]**, matched-pairs rank-biserial **−0.892**, significant under the project's primary max-statistic FWER rule at α = 0.05. Gate **FAILED**. The feature was fully built and reviewed on `feat/band-score-axes` (17 commits, 1,828 tests green) and **not merged**; the branch is parked and `docs/superpowers/specs/2026-07-19-band-score-axes-design.md` carries a SHELVED banner. What came back to DESIGN: the follow-up audit found no coordinate-frame bug and no labelling defect — "nucleic-acid-associated" bands (785, 1094, 1578 cm⁻¹ …) report **RNA as well as DNA**, and cytoplasm is dense with ribosomal RNA, so the control was mis-posed. The named next measurement is a **DNA-selective contrast (or an orthogonal DNA stain)**, not a nucleic-acid band window. Feed-forward numbers that survived the shelving (n = 2,044 cells): including multi-class "shared" band rows makes the protein and lipid projections nearly the same variable (per-cell r = **+0.9275**); restricting to class-specific rows decouples them (r = **−0.2493**), against a structural kernel overlap of **0.1089** (recorded as 0.251 at the time; the kernel became bin-integrated/unit-mass and the cosine closed-form on 2026-07-21/22 — 0.1089 is the current exact, grid-independent value and is the one to print). One physical collision is irreducible by any band-window method: protein amide I (1655, 1670 cm⁻¹) sits on the lipid C=C stretch (1660 cm⁻¹).
- **Return 3 — REFUSE TO CERTIFY. Status: SPECIFIED, NOT BUILT** (verified: `src/raman/analysis/ml/` does not exist). Two refusals, one doctrine. (a) The stain-artifact verdict map's fourth state, **UNDERPOWERED** = neither significant nor equivalent = *inconclusive, needs more cells*, and is **never** silently called clean (`docs/superpowers/specs/2026-07-15-ml-tab-design.md` §10.1). (b) The governed split choke-point **refuses to emit a "generalization" metric when `n_batches == 1`**, labelling any single-batch result loudly as *within-batch / optimistic* (same spec, §7). The same replication doctrine is specified for the statistics surface: when compared wells share one `batch_id` the advisor warns a population claim is single-batch (program plan gap 20); a contrast containing a single-well group warns that well-level inference is undefined at n = 1 (plate design §10.2–10.4). Consequence on today's data, stated plainly: the loop's answer to "how many more cells?" is **"get a second independent batch first."** That is an output, not a failure. Reinforcing quote from the ML sufficiency spec §9: at one batch the dominant unmodeled variance is *between* batches, so a fitted asymptote is **not identifiable** and extrapolating "cells needed" would systematically **under-project** the real requirement.

One design-time callout (bottom strip): some decisions cannot be made after the fact — the Experiment tab is specified to **warn before acquisition** when a plate has no unstained-control well-group, because a stain cannot be certified retroactively without one (program plan gap 21; SPECIFIED, NOT BUILT).

**Layout**

Single panel, no sub-panels. Canvas 13.333 × 7.5 in; BODY occupies y = 1.30–6.55 in.

*Top row — the forward loop (y 1.30–2.20 in, ≈17 % of body height).* Four equal boxes across the live width: each 2.65 in wide, `PANEL` fill, 1 px `RULE` border, 4 px left accent bar. Left edges at x = 0.55, 3.75, 6.95, 10.15 in (gaps 0.55 in). Box titles in HEAD caps; one ANNOTATION line beneath in the box; one JetBrains Mono ANNOTATION line at the box's bottom-left. The three forward links are drawn as **one continuous 2 px `INK-2` dataflow track** running along the boxes' vertical midline (y = 1.75 in) with an open 30° V-head in each gap — one object, not three.

*Middle — three return lanes (y 2.55–5.96 in, ≈65 % of body height).* Three stacked bands, each 1.05 in tall, 0.13 in apart, spanning x = 0.90–12.78 in. In each band:
- along the band's **top edge**, a 2 px solid `INK` causality arrow running **right → left** from x = 11.48 in (the DECIDE column's centre) to x = 0.90 in, with a solid filled triangular head at the left end;
- inside the band, three text zones — left (x 1.20–4.10 in): lane number + name, LABEL caps, +40/1000 letterspacing; centre (x 4.30–9.30 in): the worked example, two ANNOTATION lines; right (x 9.50–12.60 in): the trigger sentence, one ANNOTATION line;
- along the band's **bottom edge**, a 4 px full-width BUILD-STATUS stripe with the status word in ANNOTATION caps at bottom-right.

*The return spine.* A single 2 px `INK` vertical line at x = 0.90 in collects all three lane arrowheads and carries **one** filled arrowhead upward into the bottom edge of the DESIGN box at (x = 1.875, y = 2.20 in). This is what makes the figure a closed loop rather than a fan.

*Lane 2 only — the reject gate.* At the right end of lane 2, a `GATE` diamond 0.55 in across sits centred at (11.48, 3.85 in) containing, in ANNOTATION, `Nuclear NA > cytoplasm?`. Its **pass arm** exits right for 0.55 in as a 2 px `PROBLEM` dashed arrow with a `✕` at its midpoint and the ANNOTATION `PROBLEM` label `axes never merged`. Its **reject arm** *is* lane 2's return arrow.

*Bottom strip (y 6.05–6.45 in, ≈8 % of body).* Full-width, `PANEL` fill, 1 px `RULE` border, one LABEL-caps chip at left and one ANNOTATION line of text.

*Takeaway strip* from y = 6.65 in, 0.45 in tall, 3 px left rule in `HUMAN` `#A8623C`.

Reading order: top row left→right, then lanes top→bottom, then the bottom strip. **No locator inset** — this is a Planning figure; that corner stays empty.

**Color & style application**

- Node accent bars encode **who owns the stage** (system register): DESIGN and DECIDE = `HUMAN` `#A8623C` (a person decides); ACQUIRE = `INSTRUMENT` `#3A3F45`; ANALYZE = `SOFTWARE` `#46618C`. Box fill stays `PANEL` `#F5F7FA` with a `RULE` `#C7CDD6` border — never a hue fill.
- Return arrows and the spine are **causality arrows** (motif §6.7): 2 px `INK` `#1F2937`, solid filled triangular head. The forward track is a **dataflow arrow**: 2 px `INK-2` `#5B6572`, open V-head. The two head shapes are never mixed.
- Build status is carried by the **BUILD-STATUS stripe** (motif §6.11), redundantly encoded by fill pattern *and* a printed word: lanes 1 and 2 = solid `SOFTWARE` `#46618C` + `BUILT`; lane 3 and the bottom strip = vertical-hatched `NEUTRAL-3` `#98A1AC` + `SPECIFIED, NOT BUILT`. Vertical hatch = planned/not-built, per the fixed hatch dictionary.
- Lane 2's failure uses the **gate/reject diamond** (motif §6.10): `GATE` = `INK` outline, `PANEL` fill; the struck-out ship path is a `PROBLEM` `#C0392B` dashed arrow with a `✕`. `PROBLEM` appears **only** on that struck path and the word `FAILED` — never as a lane fill, so it never becomes a same-shape sibling of anything green.
- **No `RAMAN-532` green, no `FL1`/`FL2`, no `CELL-EDGE`, no `NUCLEUS`, no `SIG` anywhere in this figure** — there are no data marks here, and those hues are hard-reserved. Non-semantic tone separation between lanes uses `NEUTRAL-1` `#DDE1E7` band fills at alternating 0 % / 40 % opacity, plus position and the lane number.
- Type: Inter throughout; JetBrains Mono for `configs/config.yaml`, `field_reconstruction.py`, `feat/band-score-axes`, `n_batches == 1`, `batch_id`, `src/raman/analysis/ml/`.
- Dark variant: swap base tokens per §2.1 and `HUMAN`→`#D08A62`, `SOFTWARE`→`#7C9BC9`, `INSTRUMENT`→`#8B949E`, `PROBLEM`→`#E8695B`. Hatches, dashes and layout identical.

**Annotations & callouts**

Title: `The outer loop: every result names the next acquisition`
Section tag (right, ANNOTATION caps): `PLANNING` · Figure ID: `F106`

Node boxes:
- `DESIGN` / `Pre-register the analysis in config before any data exists` / `configs/config.yaml`
- `ACQUIRE` / `WITec confocal Raman, 532 nm — one dense hex grid per cell` / `grid_spacing_um = 3.0 µm  ·  laser spot Ø ≈ 1.3 µm`
- `ANALYZE` / `Krige held-out points; test under dependence` / `field_reconstruction.py · group_stats.py`
- `DECIDE` / `Is this good enough to act on?`

Lane 1 — name: `1 · CHANGE THE BUDGET`
Trigger (right): `The curve has a knee.`
Example (centre): `One dense grid per cell; sparse budgets N = 1–15 simulated by HIDING measured points.` / `Knee = smallest N with R²(N) ≥ 0.95·A. Bootstrap 2,000 resamples across cells (the cell is the unit).`
Rider (ANNOTATION, `INK-2`): `Measured knee (n points per cell): [PLACEHOLDER — presenter to supply]`
Stripe word: `BUILT — merged to main 2026-07-19`

Lane 2 — name: `2 · CHANGE THE MEASUREMENT`
Trigger (right, in `PROBLEM`): `Pre-registered control FAILED.`
Example (centre): `Predicted: nucleic-acid score higher in nuclear points. Measured Δ = −0.005435 (L2-normalised, unitless), 95 % CI [−0.00610, −0.00473], rank-biserial −0.892, FWER-significant, n = 259 paired cells.` / `Those bands report RNA as well as DNA → next control needs a DNA-selective contrast, not a band window.`
Gate diamond: `Nuclear NA > cytoplasm?` · struck pass arm: `✕ axes never merged`
Stripe word: `BUILT · RUN · FEATURE SHELVED (17 commits, 1,828 tests green, not merged)`

Lane 3 — name: `3 · REFUSE TO CERTIFY`
Trigger (right): `Neither significant nor equivalent.`
Example (centre): `UNDERPOWERED = inconclusive, needs more cells — never silently called clean. The split choke-point refuses a "generalization" metric at n_batches == 1.` / `Today's answer to "how many more cells?" is: get a second independent batch first.`
Stripe word: `SPECIFIED, NOT BUILT`

Bottom strip: chip `DESIGN-TIME ARROW · SPECIFIED, NOT BUILT` — text: `Some decisions cannot be made after the fact: warn BEFORE acquisition when a plate has no unstained-control well-group — a stain cannot be certified retroactively without one.`

Takeaway strip: `A result is not an end state — it comes back as a budget, a redesigned measurement, or a refusal to certify.`

**Deliberately omitted**

- An accuracy-vs-N sparkline in lane 1 — no real dense-grid data has been scored yet, so it would have to be stamped `SCHEMATIC — NOT MEASURED` and would weaken the one lane that is genuinely built.
- The ML data-sufficiency engine as a fourth return arrow — it is the same "change the budget" arrow at a different layer; its honesty guard is folded into lane 3's sentence instead.
- The full stain-artifact four-state verdict map — it belongs to its own Statistics figure; lane 3 needs only the fourth state.
- Cell, nucleus and laser-spot glyphs — this figure is about decisions, not about the sample; drawing them would drag reserved physical-register hues onto a systems diagram.
- The locator inset — Planning figures carry none by deck rule.

**Data / assets needed**

Mostly self-contained; every number above is verified in-repo. The presenter must supply exactly one thing: **the measured knee (points per cell) and its plateau R² from a real dense-grid acquisition**, once one has been scored in the Results → "Field Reconstruction" tab (`src/raman/analysis/field_reconstruction_panel.py`; result object from `run_field_reconstruction` in `src/raman/analysis/field_reconstruction.py`). Until then lane 1's rider stays `[PLACEHOLDER — presenter to supply]`. Verification sources, all read for this brief: `RESEARCH_NOTEBOOK.md` lines 1178–1214 (band-score axes SHELVED), 1218–1356 (gate FAILED, the measured table, and the same-day correction), 1585–1690 (Optimal Sensor Placement Phase 2); `configs/config.yaml` lines 191–258 (`targeting.sensor_placement`, `field_reconstruction`); `docs/superpowers/specs/2026-07-15-ml-tab-design.md` §7 line 112, §9, §10.1 line 160; `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md` gaps 20–21 (lines 374–384); `docs/superpowers/specs/2026-07-14-experiment-plate-architecture-design.md` §10.2–10.4 (lines 402–405); `docs/superpowers/specs/2026-07-19-band-score-axes-design.md` (SHELVED banner). Note for the presenter: the branch `feat/band-score-axes` is **not present in this clone's refs** (only `origin/feat/band-assignments-tab` and `origin/feat/phase2-tab` remain) — confirm it still exists wherever it was parked before claiming it on a slide.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in vector slide, white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left, 28 pt: "The outer loop: every result names the next acquisition"; right-aligned tag "PLANNING"; "F106" above it. Across the top, four equal boxes filled `#F5F7FA` with 1 px `#C7CDD6` borders and 4 px left accent bars — DESIGN `#A8623C`, ACQUIRE `#3A3F45`, ANALYZE `#46618C`, DECIDE `#A8623C` — joined by one continuous 2 px `#5B6572` line with open V-heads. Below, three stacked horizontal bands; each has, along its top edge, a 2 px `#1F2937` right-to-left arrow with a solid triangular head, and along its bottom edge a 4 px status stripe: bands 1 and 2 solid `#46618C` labelled "BUILT", band 3 vertical-hatched `#98A1AC` labelled "SPECIFIED, NOT BUILT". Band names in 16 pt caps: "1 · CHANGE THE BUDGET", "2 · CHANGE THE MEASUREMENT", "3 · REFUSE TO CERTIFY". All three arrows terminate on one 2 px `#1F2937` vertical spine at the far left that carries a single arrowhead up into DESIGN, closing the loop. In band 2, add a diamond outlined `#1F2937` reading "Nuclear NA > cytoplasm?" whose right-hand exit is a dashed `#C0392B` arrow with a ✕ labelled "axes never merged". Bottom: a full-width bordered strip, then a 0.45 in takeaway bar with a 3 px `#A8623C` left rule reading, in 20 pt semibold: "A result is not an end state — it comes back as a budget, a redesigned measurement, or a refusal to certify."

---

> **REVISION: MERGE→F106** — 'Every result names the next acquisition' and 'what a one-batch learning curve may claim' are the same outer loop; F107 alone is a caveat with no action.

### F107 — How much more data? The learning curve you are allowed to draw on one batch

**Section:** Planning · **Priority:** supporting · **Type:** Learning curve: empirical points with wide bootstrap bands over the observed n-range drawn solid; the extrapolation region greyed out and labelled "not identifiable at n_batches = 1"; inset budget surface over (n_cells × points-per-cell)

**Why this figure exists**

Every committee and every funder asks the same two questions of a platform claim: how many cells do you need, and when does this stop being one experiment and start being a platform. The obvious answer is a learning curve — subsample the training set, plot performance against n, fit a saturating curve, read off "≈N more cells." The spec for the data-sufficiency engine (`docs/superpowers/specs/2026-07-15-ml-tab-design.md` §9) builds exactly that facility and then forbids its most attractive output, because all current data is a single biological prep: production `batch_id` is uniformly `"batch0"`, so `n_batches = 1`. Without this figure the presenter either refuses to answer the question (reads as evasion) or answers it with an extrapolated number that is knowably biased low (reads as competence, then collapses under a reviewer who understands between-batch variance). The figure lets Herb answer the question *and* show the refusal as a designed guard rather than a missing feature.

**The one takeaway**

*A within-batch learning curve never sees between-batch variance, so at n_batches = 1 the asymptote is not identifiable and any extrapolated "cells needed" would systematically under-project the real requirement.*

**What it must show**

- **A within-batch learning curve, drawn solid only over the observed n-range.** Verbatim spec behaviour: the engine "plots the empirical learning-curve points with wide bootstrap bands and interpolates within the observed n-range only — it does *not* draw a fitted extrapolation to an asymptote" (`ml-tab-design.md` §9, line 140).
- **The observed n-range boundary at n = 2044 cells** — every cell in the reference session, a single prep (`RESEARCH_NOTEBOOK.md`:264 "the real 2044-cell session"; :4176 "2044 cells, 5239 measured points"). The count of *FL-labelled* cells actually entering the sweep is `[PLACEHOLDER — presenter to supply]`.
- **The greyed, struck-out extrapolation zone beyond that boundary**, carrying the literal reason `not identifiable at n_batches = 1` and, as the struck path itself, the forbidden fitted form: `error ≈ a·N⁻ᵇ + floor` (`ml-tab-design.md` §9, line 128).
- **Y-axis metric.** `Cross-validated Spearman ρ, predicted vs measured FL (unitless)` — the sweep's stated question is "How many labeled cells to reach ρ = X?", output "≈N more cells (95% band …), or plateaued" (§9 table, lines 132–136). Target ρ is `[PLACEHOLDER — presenter to supply]`.
- **One real anchor value:** a thin reference line at ρ ≈ 0.42, labelled as the exploratory live/dead baseline — "the AUC~0.69/ρ~0.42 live-dead baseline is exploratory, never committed" (`docs/planning/REFACTORING_PLAN.md`:234–237). This is the deck's only verified Raman→FL correlation; it is a single whole-dataset number, **not** a learning-curve point.
- **The mandatory annotation, verbatim:** "assumes new cells are exchangeable with this batch; cross-batch needs will be larger" (§9, line 140).
- **The inset budget plane over (n_cells × points-per-cell)**, because total spectra = cells × points-per-cell and the tab is meant to answer "spend the next hour on more cells or more points?" (§9, line 138). Its hard ceiling: subsampling "cannot extrapolate beyond the max collected" (§9, line 140), and the reference session has **~2.6 points/cell** (5239 points / 2044 cells; `experiments/livedead_ml_experiment.py` docstring lines 26–30 states "~2.6 points/cell here"). Plan task **4.M6** requires the sweep be bounded/disabled at that range — "no misleading 'plateaued' over 3 points" (`docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md`:502).
- **The unlock condition:** the fitted extrapolation is "enabled only once between-batch variance is in the data", i.e. **≥3 batches** (§9, line 140); **≥2 independent batches** — "independent prep/acquisition runs — *not* extra wells on one plate" — unlocks honest leave-one-batch-out (`docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md` item 3).
- **Build status:** SPECIFIED, NOT BUILT. Phase 4 of the program plan; verified — no `src/raman/analysis/ml/` directory exists. Therefore the curve shape is illustrative and must carry `SCHEMATIC — NOT MEASURED`.
- **Provenance of the guard:** it is a review finding accepted into the spec — "[DS] Data-sufficiency extrapolation is dishonest at single-batch (under-projects needs)" (program plan §D item 9, line 290).

**Layout**

Canvas 13.333 × 7.5 in. Standard bands: TITLE band top (0.45–1.20 in), BODY 1.30–6.55 in, TAKEAWAY strip from y = 6.65 in. Figure ID `F107` in ANNOTATION mono top-right; section tag `PLANNING` right-aligned on the title baseline. **No locator inset** — Planning figures omit it and the bottom-right space stays empty.

Body is an **8 + 4 column split**, reading left to right.

**Panel A — the learning curve (left, x = 0.55 → 8.62 in, full body height, ~65 % of body area).** Bottom and left spines only, in `INK`, 1 px. No top/right spines, no gridlines.
- **x-axis:** `Training cells (n cells, subsampled from one batch)`. Linear, 0 → 6000. Ticks and labels at **0, 500, 1000, 1500, 2000** only. The spine from x = 2044 rightwards is drawn `NEUTRAL-2` and carries **no ticks and no numbers** — the extrapolated range is deliberately unquantified.
- **y-axis:** `Cross-validated Spearman ρ, predicted vs measured FL (unitless)`. 0.00 → 1.00, ticks 0.00, 0.25, 0.50, 0.75, 1.00.
- **Observed region (x = 0 → 2044, ~34 % of panel width):** six filled `INK` circles, radius 5 px, at increasing n, rising and beginning to flatten. Each carries a vertical `INK-2` 1.5 px bootstrap error bar, bars visibly **wide** (roughly ±0.10 ρ at the largest n, growing to ±0.25 at the smallest) — width is the point. A `NEUTRAL-1` filled band joins the bar tops and bottoms. The interpolation through the points is a 2 px **dashed** `INK` line (`4,3`), dashed because the curve is schematic, not measured.
- **Boundary:** a 1.5 px vertical `INK-2` rule at x = 2044, label above the axis in ANNOTATION: `n = 2044 cells — the whole reference session, one prep`.
- **Extrapolation zone (x = 2044 → 6000, ~66 % of panel width):** `NEUTRAL-1` fill with a 45° `NEUTRAL-3` hatch. Continuing from the last empirical point, the tempting fitted curve is drawn as a 2 px **dashed `PROBLEM`** saturating rise to an asymptote, with a `PROBLEM` `✕` (0.22 in) at its midpoint — the struck-out-path motif (§6.7). The zone label sits inside it, LABEL weight, `PROBLEM`, two lines: `not identifiable at n_batches = 1` / `fitted asymptote error ≈ a·N⁻ᵇ + floor — refused`.
- **Target line:** horizontal 1 px dotted (`1,3`) `INK-2` line at ρ = 0.75 (illustrative position only), labelled at the left `target ρ = [PLACEHOLDER — presenter to supply]`. Where it crosses the struck curve, a small `PROBLEM` `✕` and the callout `"≈N more cells" — the number the tab will not print today`.
- **Bottom-left of the plot area:** the `SCHEMATIC — NOT MEASURED` stamp and the exchangeability annotation, both ANNOTATION in `INK-2`.

**Panel B — the acquisition-budget plane (right column top, x = 8.92 → 12.78 in, y = 1.30 → 4.30 in, ~18 % of body).** `PANEL` fill, 1 px `RULE` border.
- **x-axis:** `Points per cell (n points)`, 0 → 10, ticks 0, 2, 4, 6, 8, 10. **y-axis:** `Training cells (n cells)`, 0 → 6000, ticks 0, 2000, 4000, 6000.
- The **observed budget box** — x ≤ 2.6, y ≤ 2044 — is drawn as a clear `PAPER` rectangle with a 1.5 px `INK` border, labelled inside `observed: ≤ 2.6 points/cell × ≤ 2044 cells`. Everything outside it is `NEUTRAL-1` + 45° `NEUTRAL-3` hatch.
- A vertical 1.5 px `PROBLEM` dashed rule at x = 2.6 with the ANNOTATION label `max collected — sweep bounded here (task 4.M6)`.
- One `INK-2` iso-cost diagonal across the box labelled `total spectra = cells × points per cell`.
- A short `SCHEMATIC — NOT MEASURED` stamp bottom-left inside the panel.

**Unlock block (right column bottom, x = 8.92 → 12.78 in, y = 4.56 → 6.35 in, ~11 % of body).** `PANEL` fill, 1 px `RULE` border, 4 px left accent bar in `SOFTWARE`, and a 4 px **vertical-hatched `NEUTRAL-3` BUILD-STATUS stripe** along its bottom edge with `SPECIFIED, NOT BUILT` in ANNOTATION caps at bottom-right. A `FIX` badge (`✓ GUARD`) sits at its top-left. Three ANNOTATION lines beneath the heading.

**Takeaway strip (y = 6.65 in, full width, 0.45 in):** 3 px left rule in `PROBLEM`, then the takeaway sentence in HEAD weight 600, `INK`.

**Color & style application**

- `INK` `#1F2937` — the empirical learning-curve points, the interpolation line, axes, the observed-budget-box border, takeaway text. Measured/observed quantities own the neutral ink; nothing in this figure earns a data hue.
- `INK-2` `#5B6572` — bootstrap error bars, the target reference line, the ρ ≈ 0.42 baseline line, the iso-cost diagonal, all ANNOTATION text, the `SCHEMATIC — NOT MEASURED` stamps, and the `[PLACEHOLDER — presenter to supply]` strings.
- `NEUTRAL-1` `#DDE1E7` fill + `NEUTRAL-3` `#98A1AC` 45° hatch — the extrapolation zone in A and the un-measurable region in B. 45° is the deck's fixed *excluded* hatch, which is precisely the semantics: these regions are out of scope, not merely unbuilt.
- `NEUTRAL-2` `#BFC6CF` — the un-ticked stretch of the x-axis spine beyond n = 2044.
- `PROBLEM` `#C0392B` — used only for struck-out/forbidden things: the dashed fitted-asymptote curve and its `✕`, the `not identifiable at n_batches = 1` label, the points-per-cell ceiling rule, the takeaway strip's left rule. Never a same-shape sibling of any other coloured mark.
- `FIX` `#0F766E` — one filled `✓ GUARD` badge on the unlock block, marking the refusal as an implemented design guard.
- `SOFTWARE` `#46618C` — the unlock block's 4 px left accent bar only.
- `PANEL` `#F5F7FA` / `RULE` `#C7CDD6` / `PAPER` `#FFFFFF` — panel fills, hairlines, the clear observed-budget box.
- **Motifs reused:** struck-out/forbidden path (§6.7), fix badge (§6.9), architecture-block build-status stripe (§6.11), placeholder-as-literal-string.
- **No `RAMAN-532` green anywhere in this figure** — green would read as a prediction and would also pair badly with `PROBLEM` crimson under deuteranopia. No `FL1`/`FL2`, no `SIG`, no colour ramp. Every distinction is carried by fill state, hatch, dash and a direct label as well as by value.

**Annotations & callouts**

- Title: `How much more data? The learning curve you are allowed to draw on one batch`
- Section tag: `PLANNING` · Figure ID: `F107`
- A x-axis: `Training cells (n cells, subsampled from one batch)`
- A y-axis: `Cross-validated Spearman ρ, predicted vs measured FL (unitless)`
- Boundary label: `n = 2044 cells — the whole reference session, one prep`
- Zone label (two lines): `not identifiable at n_batches = 1` / `fitted asymptote error ≈ a·N⁻ᵇ + floor — refused`
- Target line: `target ρ = [PLACEHOLDER — presenter to supply]`
- Struck-curve callout: `"≈N more cells" — the number the tab will not print today`
- Baseline line: `ρ ≈ 0.42 — exploratory live/dead baseline, single batch, never committed to src/`
- Band label: `wide bootstrap band (resampled over cells)`
- A footer line 1: `SCHEMATIC — NOT MEASURED`
- A footer line 2: `Every projection is annotated: "assumes new cells are exchangeable with this batch; cross-batch needs will be larger."`
- A status chip (top-right inside A): `today: n_batches = 1 · production batch_id = "batch0"`
- B heading: `Where the next hour goes`
- B axes: `Points per cell (n points)` · `Training cells (n cells)`
- B box label: `observed: ≤ 2.6 points/cell × ≤ 2044 cells`
- B ceiling label: `max collected — sweep bounded here (task 4.M6)`
- B diagonal: `total spectra = cells × points per cell`
- Unlock block heading: `WHAT UNLOCKS THE FITTED CURVE` + `✓ GUARD` badge
- Unlock lines: `≥ 2 batches → honest leave-one-batch-out` / `≥ 3 batches → fitted extrapolation enabled` / `a batch is an independent prep run — not another well on the same plate`
- Build stripe caption: `SPECIFIED, NOT BUILT · Phase 4 · no src/raman/analysis/ml/`
- Takeaway: `At one batch the dominant unmodeled variance is between batches, so the asymptote is not identifiable — an extrapolated "cells needed" would under-project the real requirement.`

**Deliberately omitted**

- The third sweep (fraction of unlabeled pretraining spectra) — a third curve triples the panel for a question no committee asks first.
- A viridis surface inside panel B — the surface has never been computed; a fabricated ramp would be exactly the dishonesty the figure indicts.
- The binary ROC-AUC ≈ 0.69 baseline — the continuous ρ is the statistically sound framing at ~7 % positives, and two anchors invite comparison of incomparable metrics.
- Per-fold CV mechanics, HPO, and the split choke-point — they belong to the ML-methods figures, not to a budgeting question.
- Any concrete "cells needed" number, including a hedged one — printing it once undoes the figure.

**Data / assets needed**

None of the curve is measured; the panel is schematic by necessity and is stamped as such. Presenter must supply: (1) the target ρ for the horizontal reference line; (2) the count of FL-labelled cells that would actually enter the sweep — the 2044 figure is total cells in the reference session (`RESEARCH_NOTEBOOK.md`:264, :4176), not the labelled subset. Verified repo sources to cite in the speaker notes: `docs/superpowers/specs/2026-07-15-ml-tab-design.md` §9 (lines 126–140); `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md` §B (lines 196–201), §D item 9 (line 290), task 4.M6 (line 502); `docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md` item 3/3a; `experiments/livedead_ml_experiment.py` docstring (lines 20–30); `docs/planning/REFACTORING_PLAN.md`:234–237.

**Prompt for a graphics AI**

Draw a flat 13.333×7.5 in slide, white `#FFFFFF`, Inter type, title top-left "How much more data? The learning curve you are allowed to draw on one batch", `PLANNING` and `F107` top-right. Left two-thirds: a line chart, x "Training cells (n cells, subsampled from one batch)" 0–6000 with ticks only to 2000, y "Cross-validated Spearman ρ, predicted vs measured FL (unitless)" 0.00–1.00. Over x 0–2044 plot six filled `#1F2937` circles rising and flattening, each with a wide vertical `#5B6572` error bar, a `#DDE1E7` band between them, and a dashed `#1F2937` connecting line. From x 2044 to 6000 fill `#DDE1E7` with 45° `#98A1AC` hatch, continue the curve as a dashed crimson `#C0392B` saturating arc with a crimson ✕ on it, and label inside "not identifiable at n_batches = 1". Add a dotted `#5B6572` horizontal line "target ρ = [PLACEHOLDER — presenter to supply]" and footer text "SCHEMATIC — NOT MEASURED". Right third, stacked: a small plane, x "Points per cell (n points)" 0–10, y "Training cells (n cells)" 0–6000, with a clear white box at x≤2.6, y≤2044 labelled "observed: ≤ 2.6 points/cell × ≤ 2044 cells", everything else hatched grey, plus a dashed crimson vertical line at 2.6; beneath it a light `#F5F7FA` block with a `#46618C` left bar, a teal `#0F766E` "✓ GUARD" chip, and three lines about ≥2 and ≥3 batches. Bottom full-width takeaway with a 3 px crimson left rule. No 3D, no shadows, no icons, no green or blue.

---

> **REVISION: MERGE→F103** — Status board, dependency gating, paused register and the one paused subsystem are four views of one table. Rebuild as a matrix so it stops being bullets in a box.

### F108 — Nothing is abandoned silently: the paused, deferred and shelved register

**Section:** Planning · **Priority:** deep · **Type:** Register card grid: one card per paused item with STATE · WHY PAUSED · SAFE TO LEAVE? · WHERE TO RESUME

**Why this figure exists**

A committee looking at a platform this large silently asks two things: *what did you start and quietly abandon*, and *can any of that half-built work contaminate a number you are showing me today?* Without this slide the honest answer sounds like drift — six named features that stopped — and the presenter is on the defensive. With it, each stop is a recorded judgment with a written reason, an explicit safety argument, and a named resume document, and the pattern that emerges is that most stops are waiting on **Herb's decision** or on **more bench acquisition**, not on unfinished engineering. The single most valuable card is the band-score axes: a fully built, fully reviewed feature that was never merged because its own pre-registered biological positive control returned a negative result. That card is the proof that the pre-registration in this project has teeth — a gate that never fails is not a gate.

**The one takeaway**

*Six stopped items, six written reasons — five provably cannot produce a wrong number today, one is flagged openly, and one was stopped by its own pre-registered control failing.*

**What it must show**

Six cards, each with a fixed four-field anatomy. All quoted text below is verified against the repo; character counts are tuned to the card widths in **Layout**.

- **Card 1 — Band-score axes in Explore.** STATE `SHELVED — NEGATIVE RESULT`. Why: the spec pre-registered a biological positive control (nucleic-acid score must be *higher* in nuclear than cytoplasmic points of the same cell); it **failed** — the score is lower inside the nucleus. Numbers, all verified (`RESEARCH_NOTEBOOK.md:1255-1290`): Δ (nuclear − cytoplasm) = **−0.005435** (L2-normalised score, unitless), 95 % CI [−0.00610, −0.00473], matched-pairs rank-biserial = **−0.892**, **n = 259 paired cells** (1 785 excluded as single-region; 400 nuclear vs 4 839 cytoplasm points), significant under **max-statistic FWER @ α = 0.05**. Safe: never merged. Status: `BUILT — NOT MERGED` (17 commits, 1 828 tests green, `RESEARCH_NOTEBOOK.md:1180-1184`). Resume: `2026-07-19-band-score-axes-design.md`, which carries a SHELVED banner reading "Do not execute this document."
  **Verification flags:** (a) the notebook says the branch `feat/band-score-axes` is *parked*, but that ref is **not present in this clone** — `git for-each-ref` lists only `main`, `origin/feat/band-assignments-tab`, `origin/feat/phase2-tab`, `origin/main`. Where the parked branch lives is `[PLACEHOLDER — presenter to supply]`. (b) The spec's own banner adds a nuance the notebook entry does not: the follow-up audit concluded the **control was mis-specified, not the code defective** — "nucleic-acid-associated" bands report RNA as well as DNA and cytoplasm is dense with ribosomal RNA. The shelving decision was Herb's judgment that the feature was not worth pursuing, on top of a failed gate. Say both on the slide or in the notes; do not present it as "the code was wrong".
- **Card 2 — Shape Clusters, phases 3–5.** STATE `PAUSED AT PHASE BOUNDARY`. Why, verbatim: "right now it's just nice to be able to eyeball the shapes." Safe: **"Nothing can produce a wrong statistic today, because the promote-to-grouping-variable path is not wired"** — verified in code: `self._btn_promote.setEnabled(False)` (`shape_clusters_panel.py:335`), and `_on_promote` only opens an information dialog (`:820-829`). Status `PARTLY BUILT (PHASES 0–2)`, ~150 tests. Resume: `2026-07-19-shape-clustering-STATUS.md`, whose one non-skippable instruction is that Phase 4 must ship the confound panel and the `feature_provenance` run-path assertion *at the same time* as the grouping-variable wiring, never after.
- **Card 3 — M4 art-persistence cache.** STATE `DEFERRED, NOT CANCELLED`. Why, verbatim: the build it would cache "is inflated by a fixable defect, so caching would be benchmarked against a wrong baseline"; "Caching an avoidably-slow computation is the wrong order." Measured on the real 1.5 GB session, n = 2 per arm: a true cross-well "Open well" = **36 258 ms** (load 13 168 ms + rebuild 23 091 ms), ≈ 3× the documented 12.6 s. Safe: deferring withholds a new correctness surface over the ingest choke-point rather than adding one; eight guards **G1–G8** are recorded in advance "so the analysis is not repeated". Status `SPECIFIED, NOT BUILT`. Resume: `2026-07-20-m4-swap-cost-measurement-and-rescope.md` §4.
- **Card 4 — zarr session format.** STATE `OFF THE CRITICAL PATH`. Why: `session_zarr.py` (`SCHEMA_VERSION = 1`) exists but is **UNWIRED — zero production callers**; "putting the full zarr migration on the critical path blocks all visible plate work." Verified by grep: the only importer in `src/` is its own `test_session_zarr.py`. Safe: unwired code cannot touch a saved or loaded session. Status `BUILT, UNWIRED`. Resume: `ARCH_BACKLOG.md → C2 (human-gate)`.
- **Card 5 — Phase-5 deep models + virtual staining.** STATE `GATED ON DATA, NOT SCHEDULED`. Why, verbatim: "several research projects whose central validation (cross-batch generalization) cannot run on one batch." Trigger, verbatim: "≥N cells across ≥3 batches AND the classical zoo has plateaued on honest CV" — **N is left literally as `N` in the source**, so it must be drawn as `[PLACEHOLDER — presenter to supply]`. Safe: a gate is a refusal to make a claim, not unfinished code; until it fires the scope is "implement + within-batch sanity + N-invariance/augmentation tests only; defer HPO and any cross-batch claim." Status `SPECIFIED, NOT BUILT`. Resume: `2026-07-15-experiment-plate-ml-program-plan.md` §B.
- **Card 6 — Stats-semantics E1–E4 and the MainController redesign.** STATE `HUMAN-GATED`. Why: E1–E4 change *published numbers*, so the autonomous loop is forbidden to touch them (`ARCH_BACKLOG.md:399-403`, all marked human-gate) — FDR step-up monotonicity + Phipson–Smyth consistency; L2 near-zero-norm relative floor; small-n exact-p resolution cap; the canonical per-cell spectrum decision. The remaining `main()` decomposition is "NOT a mechanical verbatim move — it needs a design decision". Safe: **only partly** — the plate-plan review records that `preprocess(mean)` vs `mean(preprocess)` "do not commute (arPLS + L2 nonlinear)" and that the inconsistency "taints shipped Group-Stats/nucleus numbers today". This is the one card that gets an OPEN badge instead of a fix tick, and it is the reason the safety column is credible. Status `PAUSED`. Resume: `ARCH_BACKLOG.md → E1–E4, Awaiting human`.
- **A secondary read, encoded in the left accent bar of every card: what would unblock it.** Three cards wait on Herb's decision, one on more batches at the scope, one on engineering time, and one is closed by evidence.

**Layout**

Canvas 13.333 × 7.5 in. TITLE band at top-left: *Nothing is abandoned silently: the paused, deferred and shelved register*. `F108` in ANNOTATION mono top-right, section tag `PLANNING` right-aligned on the title baseline. **No locator inset** (Planning figures omit it); the reserved 2.60 × 0.52 in region at x 10.18–12.78, y 6.03–6.55 stays **empty**.

Body: a **3 × 2 card grid**, no other graphic. Live width 12.233 in, horizontal gutter 0.30 in → card width **3.878 in** (columns at x 0.550, 4.728, 8.906). Rows are 2.235 in tall with a 0.26 in vertical gutter: row 1 y 1.30–3.535, row 2 y 3.795–6.030. Reading order strictly left→right, top→bottom: **1** Band-score axes (hero, top-left) · **2** Shape Clusters · **3** M4 cache · **4** zarr · **5** Phase-5 deep models · **6** Stats-semantics E1–E4 (bottom-right, the OPEN one, so the eye ends on the honest caveat).

Each card: `PANEL` fill, 1 px `RULE` border, 0.18 in inner padding, a 4 px left accent bar, and a 4 px build-status stripe on the bottom edge. Internal stack (content height 1.875 in):
1. **0.28 in** — card name, LABEL 16 pt / 500, `INK`, left; STATE chip right-aligned on the same baseline.
2. **0.02 in** — 1 px `RULE` hairline, full inner width.
3. **0.55 in** — `WHY IT STOPPED` (ANNOTATION caps, `INK-2`) + up to 2 lines ANNOTATION 13 pt. Cards 1 and 5 get a third line for their quantitative result / trigger.
4. **0.61 in** — `SAFE TO LEAVE?` (ANNOTATION caps, `INK-2`) + a 0.26 in badge + up to 2 lines LABEL 16 pt / 500 (this is the field the takeaway is about, so it is the only body text set at LABEL weight).
5. **0.36 in** — `RESUME AT ` inline in ANNOTATION caps `INK-2`, then the document basename in JetBrains Mono 13 pt (wraps to a second line on cards 3, 5 and 6).
6. **0.19 in** — bottom baseline row: `UNBLOCKED BY: …` at the left, build-status word in ANNOTATION caps at the right.

Below the grid, one two-line ANNOTATION caption at x 0.55–9.90, y 6.10–6.50 (clear of the reserved region). TAKEAWAY strip full width from y 6.65, height 0.45 in, 3 px left rule in `FIX` `#0F766E`.

**Color & style application**

- **Card chrome** — `PANEL` `#F5F7FA` fill, `RULE` `#C7CDD6` 1 px border, `INK` `#1F2937` names, `INK-2` `#5B6572` field micro-labels and secondary text. Flat: no shadow, no rounded elevation.
- **Left accent bar (what unblocks it)** — `HUMAN` `#A8623C` on cards 2, 4, 6 (`UNBLOCKED BY: HERB'S DECISION`); `SOFTWARE` `#46618C` on card 3 (`ENGINEERING TIME`); `INSTRUMENT` `#3A3F45` on card 5 (`MORE BATCHES AT THE SCOPE`); `NEUTRAL-3` `#98A1AC` on card 1 (`CLOSED BY EVIDENCE`). Redundant-encoded by the caps word, never by hue alone.
- **Build-status stripe (§6.11 motif, unchanged)** — solid `SOFTWARE` `#46618C` = BUILT (card 1); `NEUTRAL-2` `#BFC6CF` at 50 % = PARTLY BUILT (cards 2, 4); vertical-hatched `NEUTRAL-3` `#98A1AC` = SPECIFIED, NOT BUILT (cards 3, 5); dotted `NEUTRAL-3` = PAUSED (card 6). Status word printed in ANNOTATION caps at the stripe's right.
- **Safety badges** — cards 1–5 use the **fix badge**: 0.26 in filled `FIX` `#0F766E` rounded chip, white `✓`. Card 6 uses the **OPEN** variant: same geometry, `PANEL` fill, 1.5 px `PROBLEM` `#C0392B` outline, crimson `!`. Five ticks and one open outline is the figure's 3-metre silhouette.
- **The failed control** — the **problem badge** (0.26 in filled `PROBLEM` `#C0392B` rounded square, white `!`) leads card 1's WHY line, with the words `Pre-registered positive control FAILED` in `PROBLEM`. Crimson appears nowhere else, and no green appears at all, so the deuteranopia rule (green vs crimson never as two arms of one contrast) is satisfied by construction.
- **The significance chip** — card 1 only: a filled `SIG` `#6A3D9A` chip reading `FWER-SIGNIFICANT @ α = 0.05`, because the negative result is reliable, not underpowered.
- **STATE chips** — no fill, 1 px `NEUTRAL-3` outline, `INK-2` text, LABEL caps with +40/1000 letterspacing. Card 1's chip takes a 1.5 px `PROBLEM` outline instead.
- Type: Inter throughout; JetBrains Mono for document basenames, `setEnabled(False)` and `SCHEMA_VERSION = 1`. Dark variant per §8: swap base and semantic hues to their dark-column values; hatches, dashes, badge geometry and layout identical.

**Annotations & callouts**

- Title: `Nothing is abandoned silently: the paused, deferred and shelved register`
- Card names / STATE chips: `Band-score axes in Explore` / `SHELVED — NEGATIVE RESULT` · `Shape Clusters, phases 3–5` / `PAUSED AT PHASE BOUNDARY` · `M4 art-persistence cache` / `DEFERRED, NOT CANCELLED` · `zarr session format` / `OFF THE CRITICAL PATH` · `Phase-5 deep models + virtual staining` / `GATED ON DATA, NOT SCHEDULED` · `Stats-semantics E1–E4 · MainController` / `HUMAN-GATED`
- Field micro-labels, every card: `WHY IT STOPPED` · `SAFE TO LEAVE?` · `RESUME AT`
- WHY lines: (1) `Pre-registered positive control FAILED — the nucleic-acid score is LOWER inside the nucleus, not higher.` + `Δ = −0.005435 (L2-normalised, unitless) · rank-biserial = −0.892 · n = 259 paired cells` (2) `Stopped at a phase boundary by choice: "right now it's just nice to be able to eyeball the shapes."` (3) `The build it would cache is inflated by a fixable defect — caching an avoidably-slow computation is the wrong order.` (4) `Built to Phase 1, then taken off the critical path — a full migration would block all visible plate work.` (5) `"Several research projects whose central validation — cross-batch generalization — cannot run on one batch."` + `TRIGGER: ≥ [PLACEHOLDER — presenter to supply] cells across ≥ 3 independent batches.` (6) `E1–E4 move published numbers, and re-homing main()'s state is a design call — both are human-gate categories.`
- SAFE lines: (1) `Yes — never merged; only the lab record reached main.` (2) `Yes — the promote button is disabled in code; no statistic can be run on a shape class.` (3) `Yes — deferring withholds a new correctness surface over the ingest choke-point; it adds none.` (4) `Yes — zero production callers, so it cannot touch a saved or loaded session.` (5) `Yes — a gate is a refusal to make a claim, not unfinished code.` (6) `Not fully — E4's two aggregation orders do not commute; shipped numbers depend on which one ran.`
- RESUME lines: `2026-07-19-band-score-axes-design.md` · `2026-07-19-shape-clustering-STATUS.md` · `2026-07-20-m4-swap-cost-measurement-and-rescope.md §4` · `ARCH_BACKLOG.md → C2 (human-gate)` · `2026-07-15-experiment-plate-ml-program-plan.md §B` · `ARCH_BACKLOG.md → E1–E4, Awaiting human`
- Bottom caption (two lines): `A negative result is still a result: the shelved feature left a standing rule — project only onto class-specific bands, and quote the measured kernel overlap (0.1089) rather than assert independence.`
- Takeaway strip: `Six stopped items, six written reasons — five provably cannot produce a wrong number today, one is flagged openly, and one was stopped by its own pre-registered control failing.`

**Deliberately omitted**

- The repo-root `STATUS.md` — it is the WITec instrument-PC coordination file (newest Message Log entry 2026-07-04), not a program status board; showing it would misrepresent what it is.
- The seven pre-existing bugs B1–B7 that the M4 measurement surfaced — they are defects, not pauses, and belong to the Problems section.
- Dates, commit hashes and branch names inside the graphic — deck rule; they go in the speaker notes.
- Effort/size estimates for the unbuilt shape-clustering phases — they invite a schedule question this figure is not answering.
- Any timeline, Gantt bar or "% complete" — none of these items has a scheduled restart, and drawing one would be fiction.

**Data / assets needed**

Fully schematic — no plot, no image, no export. Every string is quotable from: `docs/superpowers/specs/2026-07-19-shape-clustering-STATUS.md`; `docs/superpowers/specs/2026-07-20-m4-swap-cost-measurement-and-rescope.md` (§1 table, §2, §4); `RESEARCH_NOTEBOOK.md:1178-1300` (band-score SHELVED entry and the measured gate table); `docs/superpowers/specs/2026-07-19-band-score-axes-design.md` (SHELVED banner); `docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md` (Part I items 4 and 5); `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md` §B; `docs/planning/ARCH_BACKLOG.md:399-403` and "Awaiting human"; `src/raman/analysis/shape_clusters_panel.py:29-32, 334-336, 820-829`; `src/raman/session/session_zarr.py:35`.
Presenter must supply: the `N` in the Phase-5 trigger (literally `N` in the source) and the location of the parked `feat/band-score-axes` branch (absent from this clone's refs).

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in light slide, Inter type, no shadows or gradients. Top-left title "Nothing is abandoned silently: the paused, deferred and shelved register"; "F108" and "PLANNING" at top-right in grey #5B6572. Body: a 3 × 2 grid of six identical register cards, each 3.88 × 2.24 in, fill #F5F7FA, 1 px #C7CDD6 border, a 4 px coloured bar on the left edge and a 4 px status stripe on the bottom edge. Every card stacks: bold card name with an outlined all-caps STATE chip at its right; a hairline; "WHY IT STOPPED" plus two small grey lines; "SAFE TO LEAVE?" plus a 0.26 in badge and two larger dark lines; "RESUME AT" plus a monospaced filename; then a small caps row reading e.g. "UNBLOCKED BY: HERB'S DECISION" and a status word. Cards 1–5 use a teal #0F766E filled badge with a white check; card 6 uses a white badge with a 1.5 px crimson #C0392B outline and a crimson "!". Card 1 (top-left) additionally leads its WHY line with a filled crimson #C0392B square badge and the crimson words "Pre-registered positive control FAILED", and carries a purple #6A3D9A chip "FWER-SIGNIFICANT @ α = 0.05". Left bars: #A8623C on cards 2, 4, 6; #46618C on card 3; #3A3F45 on card 5; #98A1AC on card 1. Leave the bottom-right 2.6 × 0.5 in empty. Bottom full-width strip: a 3 px #0F766E rule then the sentence "Six stopped items, six written reasons — five provably cannot produce a wrong number today, one is flagged openly, and one was stopped by its own pre-registered control failing."

---

### G17 — The scale envelope of a 24-well plate

**Section:** Planning · **Priority:** core · **Type:** measured stacked-bar chart + residency ledger (2 panels, 7+5 split)

**Why this figure exists**
Every forward-looking figure in the deck — the Experiment/plate architecture, the ML program, the LOBO story — assumes the app can hold a 24-well plate, and no figure anywhere states what that costs. The number the whole plate/ML plan was written against ("swap-in ≈ 12.6 s") was measured wrong: `scripts/bench_swap.py` performs a *self*-swap, the rebuild gate short-circuits on an unchanged signature, and the benchmark therefore timed the session load alone. A real well→well open costs a measured **36.3 s**. This figure puts that correction on a slide, next to the one architectural decision that makes 24 wells possible at all — that only one well is ever materialized. It is also one of the few figures in the deck carrying a real instrumented measurement rather than a schematic, and it rescues the Planning section from asserting scalability it never quantified.

**The one takeaway**
*Only one well is ever in RAM — and opening it costs a measured 36.3 s, not the planned 12.6 s.*

**What it must show**

Panel A — measured cost of one "Open well", all from `docs/superpowers/specs/2026-07-20-m4-swap-cost-measurement-and-rescope.md` §1 (mirrored in `RESEARCH_NOTEBOOK.md:224-227`):

- Self-swap arm (the documented baseline): load **13,070 ms**, rebuild **11 ms** (no-op), total **13,081 ms**.
- Cross-well arm (a real well→well open): load **13,168 ms**, rebuild **23,091 ms**, total **36,258 ms**.
- The superseded figure **12.6 s**, struck through, with the reason: the rebuild short-circuits when the signature is unchanged.
- Ratio, arithmetic on the above: **≈2.9× the documented 12.6 s**.
- Reference values from the same run, as text not marks: cold session load **21,880 ms**, cold build **19,717 ms**.
- The plan's own acceptance bound: **warm swap < 500 ms** (`docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md` A6, line 125) — i.e. today is **≈72×** over budget.
- Provenance chip: `n = 2 per arm · Save_Session_21_Date_7_7_26.zip · 2,044 cells · native Qt, window painted invisibly`. Machine: `[PLACEHOLDER — presenter to supply]` CPU / RAM.

Panel B — where the other 23 wells live:

- The 24-well plate map A1–D6 (`plate_well_ids()`, `src/raman/session/experiment.py:16-19`), one well filled (active), 23 open.
- LAZY model (BUILT): 1 × full `AppState` resident; 23 × `WellHandle` = "metadata + an on-disk bundle reference + status — never bf_img/labels/FL arrays" (`experiment.py:22-33`). Peak RSS = `[PLACEHOLDER — presenter to supply]` GB.
- NAIVE model (REJECTED): 24 × resident `AppState`. Total RAM = `24 × [PLACEHOLDER — presenter to supply]` GB. The plan's words, quoted as an estimate and labelled unmeasured: *"24 materialized wells is tens of GB"* (A0, plan line 62-64).
- Per-handle overhead: `[PLACEHOLDER — presenter to supply]` MB.
- The one memory-adjacent number that **is** real: one well's bundle on disk = **1.65 GB** (`docs/CODEBASE_HEALTH.md:290`) — flag that other docs say 1.5 / 1.6 GB for the same file; presenter confirms before printing.
- Derived-arithmetic footnote: 24 × 36.3 s = **14.5 min** to open every well once (arithmetic on the measured value, not itself measured).

**Layout**

Canvas 13.333 × 7.5 in. Title band top-left: "The scale envelope of a 24-well plate", `PLANNING` tag right-aligned same baseline, `G17` in mono above it. **No locator inset** — Planning figures carry none; the bottom-right 2.60 × 0.52 in stays empty.

Body 1.30–6.55 in, 7+5 column split, 0.30 in gutter.

**Panel A** (cols 1–7, ~7.0 in wide), head "What one well costs (measured)". Horizontal stacked bars, x = `Time (s)`, range 0–40, ticks at `0 · 10 · 20 · 30 · 40`, no gridlines beyond those five, no top/right spine. Two bars, 0.55 in tall, 0.45 in apart:

- Row 1 (y upper), left label two lines: `Self-swap` / `what the plan quoted`. Segments: load 0→13.07 s, rebuild 13.07→13.08 s (a hairline sliver, so the `11 ms` value is called out on a leader line, never squeezed inside). Total `13.08 s` at the bar end.
- Row 2 (y lower), left label: `Cross-well open` / `the real cost`. Segments: load 0→13.17 s, rebuild 13.17→36.26 s. Total `36.26 s` at the bar end, in LABEL weight 500 — this is the one number the figure is about.
- A dashed vertical rule at x = 0.5 s spanning both bars, labelled beneath the axis: `plan target < 0.5 s (A6)`.
- Segment names printed once, in place, on the widest occurrence of each: `load` inside the row-2 load segment, `rebuild` inside the row-2 rebuild segment. No legend.
- Reference line of ANNOTATION text under the axis label; provenance chip bottom-left of the panel.

**Panel B** (cols 8–12, ~4.9 in wide), head "Where the other 23 wells live". Top third: the plate map, 4 rows × 6 columns of 0.30 in circles, row letters A–D left, column numbers 1–6 above, 0.10 in spacing. `A1` filled solid; the other 23 open. Two in-place labels with short leaders: `1 active — full AppState in RAM` → A1; `23 handles — a path and a metadata dict` → the open block.

Bottom two thirds: two stacked ledger blocks, each a rectangle with a 4 px left accent bar and a 4 px BUILD-STATUS stripe along its bottom edge.

- Upper block `LAZY (per-well handles)`: solid stripe = BUILT, status word `BUILT` bottom-right, module name `session/experiment.py` in mono, RSS placeholder line beneath.
- Lower block `NAIVE (24 resident AppStates)`: the whole block is crossed by one dashed struck-out arrow with a `✕` at its midpoint, running from the plate down into the block; reason text beside it. Stripe: vertical hatch = NOT BUILT, status word `REJECTED`.
- The measured disk-size line sits between the plate and the upper block, full panel width, in ANNOTATION.

Takeaway strip from y = 6.65 in: 3 px left rule, one line, HEAD weight.

**Color & style application**

- **Bar segments (non-semantic categories → NEUTRAL ladder + direct labels, per §2.7):** `load` = `NEUTRAL-2` `#BFC6CF`; `rebuild` = `NEUTRAL-4` `#6B7480`. ~29 L* apart, so they survive the greyscale test as same-shape fills. Each is directly labelled; no legend.
- **`PROBLEM` `#C0392B`** — used only as a badge and a struck-out element, never as a data bar: the problem badge on the self-swap row, the struck-through `12.6 s`, and the dashed `✕` arrow killing the 24-resident model. No `RAMAN-532` green appears anywhere in this figure, so the green/crimson deuteranopia collision cannot arise.
- **`FIX` `#0F766E`** — one filled chip with a `✓` on the LAZY block reading `BUILT`, and its 4 px left accent bar. No other teal.
- **`SOFTWARE` `#46618C`** — the BUILD-STATUS stripe under the LAZY block (solid = BUILT), per motif 11.
- **`NEUTRAL-3` `#98A1AC`** — vertical-hatched stripe under the NAIVE block (= specified/not built), and the 23 open plate circles' 1 px stroke on `PANEL` `#F5F7FA` fill. Active well `A1` filled `NEUTRAL-4` `#6B7480`. Fill state, not hue, carries "resident vs on disk".
- **`INK` `#1F2937`** type and axis; **`INK-2`** `#5B6572` for ticks, units, provenance chip, reference line, and every `[PLACEHOLDER — presenter to supply]` string.
- **`RULE` `#C7CDD6`** hairlines and the 5 x-ticks. Panels `PANEL` fill, 1 px `RULE` border, no shadow.
- Takeaway strip left rule: `PROBLEM` `#C0392B` (the figure's dominant semantic).
- Motifs reused: **layer-block (11)** for the two ledger blocks, **problem badge (8)**, **fix badge (9)**, **struck-out path (7)**. Dark variant swaps to the §2.1 dark column; hues lighten, hatch/dash/shape/layout unchanged.

**Annotations & callouts**

- Title: `The scale envelope of a 24-well plate`
- Section tag: `PLANNING` · Figure id: `G17`
- Panel A head: `What one well costs (measured)`
- Row 1 label: `Self-swap` / `what the plan quoted`
- Row 2 label: `Cross-well open` / `the real cost`
- Segment labels: `load` · `rebuild`
- Leader on row 1 rebuild: `rebuild = 11 ms — the gate short-circuits when the build signature is unchanged`
- Bar-end values: `13.08 s` · `36.26 s`
- Problem badge line: `! The quoted baseline measured half the work`
- Struck text beside it: `12.6 s` (struck through) then `≈2.9× low`
- Target rule label: `plan target < 0.5 s (A6) — today is ≈72× over`
- Axis title: `Time (s)`
- Reference line: `Same run, for reference: cold session load 21.9 s · cold build 19.7 s`
- Provenance chip: `n = 2 per arm · Save_Session_21_Date_7_7_26.zip · 2,044 cells · native Qt · machine [PLACEHOLDER — presenter to supply]`
- Panel B head: `Where the other 23 wells live`
- Plate labels: `1 active — full AppState in RAM` · `23 handles — a path and a metadata dict`
- Disk line: `One well's bundle on disk: 1.65 GB`
- Upper block: `LAZY (per-well handles)` / `session/experiment.py` / `Peak RSS: [PLACEHOLDER — presenter to supply] GB — never measured` / stripe word `BUILT` / chip `✓ BUILT`
- Lower block: `NAIVE (24 resident AppStates)` / `24 × [PLACEHOLDER — presenter to supply] GB` / stripe word `REJECTED`
- Struck-arrow reason: `Rejected at plan review: "24 materialized wells is tens of GB" (estimate, unmeasured)`
- Footnote: `24 × 36.3 s = 14.5 min to open every well once (arithmetic, not measured)`
- Takeaway: `Only one well is ever in RAM — and opening it costs a measured 36.3 s, not the planned 12.6 s.`

**Deliberately omitted**

- The seven correctness bugs B1–B7 found during the same measurement — a different claim, so a different figure.
- The eight mandatory cache guards G1–G8 — they belong to a deferred milestone, not to the envelope.
- Why the rebuild is slow (per-cell `pybaselines.Baseline` construction, ~7,300 arPLS solves) — a cause, not a cost, and it doubles the object count.
- Swap-*out* cost (≈0 ms) — a zero-height bar teaches nothing.
- Any depiction of zarr, sharding, or the on-disk store's internals — this figure is about residency, not format.

**Data / assets needed**

**Panel A needs no new run — every number is already committed.** Panel B's memory column **cannot be produced from the app today**: no RSS measurement exists anywhere in the repo, so the two RAM figures and the per-handle overhead are drawn as literal placeholders, and the naive-model total is drawn as a quoted plan *estimate*, explicitly labelled unmeasured.

1. **Primary numbers (open, copy, done):** `docs/superpowers/specs/2026-07-20-m4-swap-cost-measurement-and-rescope.md`, §1 table (load / rebuild / total per arm) and the reference line "cold session load 21,880 ms; cold build 19,717 ms". Same table mirrored at `RESEARCH_NOTEBOOK.md:224-227`, with the in-place correction of the old claim at `RESEARCH_NOTEBOOK.md:672-679`. Note the spec is dated **2026-07-20**, not 07-21.
2. **The <500 ms target:** `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md` A6 (lines 119-125). The lazy-vs-naive memory model: A0, lines 62-70, and its review disposition at line 272.
3. **To re-derive the self-swap arm** (the 13.1 s bar): `python scripts/bench_swap.py "data/targeting/sessions/Save_Session_21_Date_7_7_26.zip" --repeat 3`. Prints `out(quiesce+capture)` / `in(load+rebuild+restore)` per swap plus an average. Requires a real logged-in desktop session — the native Qt platform is mandatory (`QT_QPA_PLATFORM=offscreen` kills napari's vispy canvas with `GLError 1282`); no window appears, the main window is flagged `WA_DontShowOnScreen`.
4. **The cross-well arm (36.3 s) is NOT reproducible from a committed script** — the instrumentation was a one-off subclass, described but not checked in (spec §5). To reproduce: subclass `WellSwapDriver` (`src/raman/app/well_swap.py:167-176`) overriding only `_materialize_destination`, timing `self._tw._load_session_path(path)` and `self._force_sync_rebuild()` as two separate statements, and set `_art["built_from"]` to an invalid value immediately before `swap_active` so the rebuild gate at `explore_window.py:1846-1848` does not short-circuit. If the presenter does not want to re-run it, cite the spec table as-is — it is the committed record.
5. **Session bundle size:** `Get-Item "data\targeting\sessions\Save_Session_21_Date_7_7_26.zip" | Select-Object -ExpandProperty Length`. The repo is inconsistent — 1.5 GB (spec §1), 1.6 GB (`docs/CLOUD_SETUP.md:75`), 1.65 GB (`docs/CODEBASE_HEALTH.md:290`, `docs/planning/refactor/SESSION_LOG.md:234`). Print whatever the command returns. The file is not in git; it exists only on Herb's machine.
6. **Optional real-UI inset for Panel B (recommended — it makes the lazy model literal):** run `python src/raman/app/napari_explorer.py --config configs/config.yaml`, load the session, then click the **Experiment** item in the menubar. The 24-well plate renders A1 as *acquired* and the other 23 as *empty*, because a legacy single session bootstraps as a one-well `Experiment` (`src/raman/app/napari_explorer.py:786-794`) — the screenshot *is* the residency argument. The button reads **"Open A1 in Targeting →"** (`src/raman/app/experiment_panel.py:452,488`) and the progress label reads **"Acquired 1 of 24"** (`:515`). Crop to the plate widget + button. `gui_capture` has **no** Experiment scenario (its modes are targeting_setup / explore / results / help / napari_canvas), so grab it by hand or with `gui_probe.save_grab(central, "plate.png")` inside a `_CAPTURE_READY` callback.
7. **RSS is genuinely unmeasured.** `scripts/` contains only `aws_bootstrap.sh`, `bench_swap.py`, `run_cloud_golden.sh`, `setup-uv-env.ps1`. The plan's Task 0.4 `bench_well_rss.py` (plan line 236) was never written, and gap 14 (line 364) records that no numeric RSS budget was ever set. Do not fill these in from intuition.
8. **Cell count** for the provenance chip: 2,044 cells on this session (`RESEARCH_NOTEBOOK.md:524`); the spec's rebuild discussion says ~2,045 preprocessing calls — quote 2,044 cells.

**Prompt for a graphics AI**

Draw a flat 16:9 slide, white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left "The scale envelope of a 24-well plate" in `#1F2937`; "PLANNING" right-aligned in `#5B6572`. Left 55%: a panel headed "What one well costs (measured)", two horizontal stacked bars, x-axis "Time (s)" 0–40, ticks every 10, no gridlines. Top bar "Self-swap — what the plan quoted": `#BFC6CF` to 13.07 s plus an 11 ms sliver, end "13.08 s". Bottom bar "Cross-well open — the real cost": `#BFC6CF` to 13.17 s then `#6B7480` to 36.26 s, segments labelled "load" and "rebuild" in place; end value "36.26 s". A crimson `#C0392B` badge with "!" reads "The quoted baseline measured half the work", beside a struck-through "12.6 s". A dashed vertical rule near zero reads "plan target < 0.5 s (A6)". Right 45%: a 4×6 circle grid, one filled `#6B7480`, 23 open with `#98A1AC` strokes; beneath, two bordered blocks — "LAZY (per-well handles)", teal `#0F766E` accent, "✓ BUILT" chip, "Peak RSS: [PLACEHOLDER — presenter to supply] GB"; and "NAIVE (24 resident AppStates)" struck by a dashed `#C0392B` arrow with a "✕". Bottom strip, 3 px `#C0392B` rule: "Only one well is ever in RAM — opening it costs a measured 36.3 s, not the planned 12.6 s."

---
