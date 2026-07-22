# Open Questions — 5 figures

| ID | Status | Priority | Title |
|---|---|---|---|
| F109 | MERGE→F110 | core | The four open questions, each with the pre-registered rule that closes it |
| F110 | KEEP | core | What would falsify this platform - and the gate that already fired |
| F111 | KEEP | core | Single-cell purity: the 1.3 um laser footprint against the cell boundary |
| F112 | KEEP | supporting | Two pixel sizes that disagree by 2x, and nothing reconciles them |
| F113 | MERGE→F103 | deep | Shape clustering is paused because the circularity guardrail is not wired yet |

---

> **REVISION: MERGE→F110** — Both are pre-registered decision rules. F110 wins because one gate has actually fired (F101), making it evidence not intent; F109's four questions become its left column.

### F109 — The four open questions, each with the pre-registered rule that closes it

**Section:** Open Questions · **Priority:** core · **Type:** 4-row status board: question | status chip (ANSWERED / OPEN / BLOCKED-ON-DATA) | evidence or the pre-registered closing rule

**Why this figure exists**

By this point the audience has seen a working platform, a modest but real Raman→stain result, and a long list of engineering. The question in their heads is the one every committee asks: *what do you actually not know yet, and how will you know when you know it?* This board answers it in one screen by putting each of the four core scientific unknowns next to the rule that decides it — rules written into design docs **before** the data was looked at, not judgements made after. That distinction is the whole credibility argument of the section: the per-point-FL win was declared a win by a decision rule fixed in `2026-07-14-per-point-fl-colocalization-design.md` §6 before the experiment ran, and the still-open aggregation question already has its criterion locked (`2026-07-20-plate-plan-codebase-review.md` Part 0 item 4) so nobody can pick the operator whose in-sample ρ looks best. Without this figure the remaining talk sounds like a wish list of things that might be done someday; with it, every later Open-Questions figure reads as a detail view of one row.

**The one takeaway**

*All four unknowns already have a decision rule fixed in advance — two are closed by theirs, one is waiting on an A/B that has not been run, and one cannot be answered at all until a second independent batch exists.*

**What it must show**

Four rows, three columns. Every number below is verified in the repo at the cited path; nothing here is estimated.

**Header row (column titles):** `The question` · `Status` · `Evidence, or the pre-registered rule that closes it`

**Row Q1 — "Should a Raman point be labelled with the fluorescence under its own laser spot, or with the whole-cell mean?" · chip: ANSWERED**
- Rule, fixed before running (`docs/superpowers/specs/2026-07-14-per-point-fl-colocalization-design.md` §6, "Decision rule (fixed now)"): at a **fixed** evaluation target (T_local primary, T_cell confirmatory), training on local labels must beat training on global labels **by more than the paired-difference CI**, with controls intact; a null counts as "no effect" only if the §6.8 synthetic positive control passed, otherwise it is reported as "underpowered".
- Result (`RESEARCH_NOTEBOOK.md`, entry **2026-07-14 — Per-point fluorescence co-localization**, lines 4215–4218): paired **Δ(local − global) at fixed T_local = +0.216 [+0.195, +0.238]**; within-cell **Δ = +0.311 [+0.287, +0.336]**. Units: Δ Spearman ρ (unitless); Spearman ρ is the design's primary metric (spec line 222).
- Not a point-count artifact (`RESEARCH_NOTEBOOK.md:4236–4238`): at **≥4 points (504 cells) Δ = +0.253 [+0.220, +0.290]**; at **>4 points (212 cells, each with exactly 5 points) Δ = +0.267 [+0.210, +0.323]**.
- Controls (`RESEARCH_NOTEBOOK.md:4223–4226`): permuted-label control collapses to **ρ ≈ 0.04 / −0.03**; the synthetic positive control passes; reproduces on an **independent 600-cell subsample** (within-cell Δ **+0.438 [+0.365, +0.500]**).
- n chip: **n = 2,044 cells · 5,239 measured points · 2.56 points/cell · single batch** (`RESEARCH_NOTEBOOK.md`, same entry, "What" paragraph + "Caveats").
- Answered ≠ shipped: `point_fl`, `point_xy`, `point_region` are **reserved slots, empty at v1** — `src/raman/session/raman_dataset.py` docstring lines 17–19 and fields lines 61–63.
- *Correction to the research packet:* the packet cited `RESEARCH_NOTEBOOK.md:4074-4077 / 4082-4087 / 4094-4098`; the notebook has grown since (newest-first), and the verified lines are **4215–4218, 4223–4226, 4236–4238**. The packet's "at exactly 5 points" is verified as ">4 points (212 cells, each with *exactly* 5 points)".

**Row Q2 — "What is the canonical per-cell spectrum: preprocess(mean) or mean(preprocess)?" · chip: OPEN**
- Why it matters: three orders **ship today and do not commute** (arPLS + L2 are non-linear) — `preprocess(mean)` on the Group-Stats/ingest path (`src/raman/analysis/analysis_ingest.py:149`, `preprocessor.fit_transform(means_raw, …)`), `mean(preprocess)` in the nucleus-vs-cytoplasm paired test, and `coprimary.py`'s raw-arm order. Source: `docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md` Part I row 4. It taints shipped Group-Stats / nucleus numbers today.
- Rule, locked 2026-07-20 (same doc, Part 0 item 4 and P0 item 4): decided by **pre-registered cross-validated predictive ρ on held-out cells with bootstrap CIs**, criterion chosen a-priori — explicitly **not** the in-sample ρ that looks best; **tie inside the CI → the physically-motivated operator**, with both reported as a sensitivity arm; decided on the current batch now and **re-confirmed under LOBO at batch 2**; it is an **exit gate for Phase 3**.
- Blocking status: this is the "one operator decision" — the A/B has not been run.

**Row Q3 — "Is the Raman→stain signal biology, or a cell-size / thickness confound?" · chip: ANSWERED, with one hardening step still open**
- Evidence: a **morphology-only (cell area) control runs in every arm** — `experiments/livedead_ml_experiment.py:155–163` (regression) and `:217–226` (classification), features `[area_px, log1p(area_px)]`. Raman beats it: **continuous Spearman ρ ≈ 0.42, binary AUC ≈ 0.69, both beating the morphology-only and permutation controls** (`experiments/README.md:57–59`; the same numbers are re-stated in `docs/superpowers/specs/2026-07-15-ml-tab-design.md:24`).
- Still open (draw as an OPEN sub-badge inside the cell, not a second chip): the CV is a **random `StratifiedKFold`** (`experiments/livedead_ml_experiment.py:134`), which ignores spatial autocorrelation across one slide, so effect sizes are optimistic until a **spatial-block `GroupKFold`** is added — `docs/planning/EXTERNAL_REVIEW_2026-07-13.md` finding **S4** (line 142), status ✔ CONFIRMED. A second, separate optimism is logged in `docs/planning/REVIEW_FINDINGS.md:174` (best-of-nine model selection on the same OOF metric, no outer split).

**Row Q4 — "How many cells, and how many batches, are enough?" · chip: BLOCKED-ON-DATA**
- Why it cannot be answered now: at one batch the dominant unmodelled variance is **between-batch**, which a within-batch learning curve never sees, so a fitted asymptote is **not identifiable** and any "cells needed" extrapolation would systematically under-project (`docs/superpowers/specs/2026-07-15-ml-tab-design.md` §9, "Honesty guard", line 140).
- Rule, pre-registered: the sufficiency engine **plots empirical learning-curve points with wide bootstrap bands and interpolates within the observed n-range only — it draws no fitted asymptote**, and annotates every projection "assumes new cells are exchangeable with this batch"; full saturating-curve extrapolation unlocks only **once ≥3 batches exist** (same §9).
- Unlock trigger for honest generalization: **≥2 independent batches = independent preps, not extra wells on one plate** (`…plate-plan-codebase-review.md` Part 0 item 3, lines 31–37). Production `batch_id` today is the single **`"batch0"`** placeholder (`src/raman/analysis/batch_grouping.py:19`, `LEGACY_BATCH = "batch0"`; Part 0 item 3a).
- Second bound: the points-per-cell sweep has real range **only on dense-grid (OSP) acquisitions**; routine radial scans give ~**2–3 points/cell**, so the sweep is bounded/disabled there (Part 0 item 5, lines 55–59).
- *Correction to the research packet:* the packet folded the two thresholds together. Verified: **≥2 batches** unlocks honest leave-one-batch-out; **≥3 batches** unlocks the fitted asymptote.

**Caveat footer (one ANNOTATION line, full width):** the two ANSWERED rows rest on a **single batch of Huh7 cells on one coverslip**; both are re-tested at batch 2.

**Layout**

Canvas 13.333 × 7.5 in. Standard TITLE band; title left-aligned at the left margin on one line; `F109` in ANNOTATION mono top-right with the section tag `OPEN QUESTIONS` beneath it at the right margin.

**BODY (y = 1.30 → 6.55 in). One panel, no sub-panels — a three-column table-graphic.** Column x-positions (12-column grid, live width 12.23 in):

- **Column 1 — "The question":** x = 0.55 → 3.45 in (2.90 in).
- **Column 2 — "Status":** x = 3.60 → 5.30 in (1.70 in).
- **Column 3 — "Evidence, or the pre-registered rule that closes it":** x = 5.45 → 12.78 in (7.33 in).

**Header band:** y = 1.30 → 1.64 in. Three column titles in HEAD (20 pt / 600), `INK`. A 1 px `RULE` hairline runs the full live width at y = 1.68 in.

**Four rows, each 1.15 in tall, 0.06 in gap, tops at y = 1.76 / 2.97 / 4.18 / 5.39 in** (last row bottom 6.54 in). Each row is a `PANEL`-filled band (`#F5F7FA`) with a 1 px `RULE` top and bottom hairline and a **3 px left accent bar** in the row's status colour. Inner padding 0.14 in.

Inside each row, left to right:
1. A row tag `Q1`…`Q4` in ANNOTATION mono, `INK-2`, at the row's top-left, 0.10 in above the question text.
2. The question in LABEL (16 pt / 500), `INK`, wrapping to at most three lines inside column 1.
3. The status chip, **vertically centred in column 2**: a 1.55 × 0.40 in rounded chip (corner radius 0.03 in) with the status word in LABEL ALL-CAPS, +40/1000 letterspacing.
4. The evidence/rule text in column 3: **line 1 = the rule** (LABEL, `INK`, prefixed by the small-caps kicker `RULE —`), **line 2–3 = the numbers or the blocker** (ANNOTATION, `INK-2`). Machine strings (`analysis_ingest.py`, `point_fl`, `batch0`, `StratifiedKFold`) set in JetBrains Mono at the same size as their line.

**The one quantitative inset — inside row Q1's column 3, right-aligned, 2.55 × 0.62 in:** a mini effect-size strip. One horizontal axis, `Δ Spearman ρ (local − global, unitless)`, range **0 → 0.35**, ticks at **0, 0.1, 0.2, 0.3** only, no spines, no gridlines; a 1 px `RULE` vertical hairline at 0 labelled `0`. Two rows of marks, top to bottom: `at fixed T_local` = filled `SIG` disk at **+0.216** with whiskers to **+0.195 / +0.238**; `within-cell` = filled `SIG` disk at **+0.311** with whiskers to **+0.287 / +0.336**. Both labels sit directly left of their marks in ANNOTATION. Both CIs exclude 0 — that is the entire point of the inset.

**Caveat footer:** one ANNOTATION line, `INK-2`, full width, baseline at y = 6.58 in, immediately above the takeaway strip.

**Locator inset: OMITTED** — this is an Open-Questions figure (§5). The bottom-right 2.60 × 0.52 in region stays empty; nothing else may occupy it.

**TAKEAWAY strip:** full width from y = 6.65 in, height 0.45 in, 3 px left rule in `FIX` `#0F766E`, sentence in HEAD weight 600, `INK`.

**Reading order:** title → column headers → Q1 row (question → chip → rule → CI inset) → Q2 → Q3 → Q4 → caveat footer → takeaway. Approximate canvas share: header band 6 %, four rows ~76 % (19 % each), caveat 3 %, takeaway 9 %, margins the rest.

**Color & style application**

- **ANSWERED chip (Q1, Q3)** — the deck's **fix badge** (§6.9): solid `FIX` `#0F766E` fill (dark `#31A79D`), white `✓` glyph, word `ANSWERED` in white. Row left accent bar `FIX`.
- **OPEN chip (Q2)** — the deck's **open-item badge** (§6.9): `PANEL` `#F5F7FA` fill (dark `#1B2129`), 1.5 px `PROBLEM` `#C0392B` outline (dark `#E8695B`), `!` glyph and the word `OPEN` in `PROBLEM`. Row left accent bar `PROBLEM`.
- **BLOCKED-ON-DATA chip (Q4)** — same open-badge geometry and `PROBLEM` outline, plus a **vertical hatch** across the chip interior in `NEUTRAL-3` `#98A1AC` (the deck's fixed "planned / not built / waiting" hatch angle), word `BLOCKED ON DATA`. Row left accent bar `PROBLEM`. Redundant encoding is therefore fourfold — fill state, glyph, hatch, and the literal word — so the board survives greyscale and deuteranopia with colour removed.
- **Q3's sub-badge** — a 0.18 in open-item badge (`PANEL` fill, 1.5 px `PROBLEM` outline, `!`) sitting at the start of the "still open" line only; it is smaller than a status chip and inside column 3, so it can never be mistaken for the row's status.
- **CI inset marks** — `SIG` `#6A3D9A` (dark `#A87CD6`), **filled disks with solid whiskers**, per §2.3 (significant ⇒ solid fill + filled marker). Zero hairline and ticks `RULE` `#C7CDD6`; axis label and ticks `INK-2` `#5B6572`.
- **Everything structural** — row fill `PANEL`, hairlines `RULE`, primary text `INK` `#1F2937`, secondary/provenance text `INK-2` `#5B6572`. No neutral ladder beyond this; there are no non-semantic categories in this figure.
- **Takeaway left rule** — `FIX` `#0F766E`: the figure's claim is that pre-registered rules close questions.
- Motifs reused: **fix badge** and **open badge** (§6.9) as the status chips; the **build-status vertical hatch** (§6.11) as the "waiting on data" texture. No cell glyphs, no laser spots, no arrows — this is a board, not a flow. Flat only; no shadows, no rounded cards with elevation, no gradient anywhere.
- Dark variant: swap `PAPER`/`PANEL`/`RULE`/`INK`/`INK-2`/`NEUTRAL-3` to the dark column and each semantic hue to its dark value; hatch angle, chip geometry, marker shapes and layout identical.

**Annotations & callouts**

- Title: `The four open questions, each with the pre-registered rule that closes it`
- Column heads: `The question` · `Status` · `Evidence, or the pre-registered rule that closes it`
- Q1 question: `Should a Raman point be labelled with the fluorescence under its own laser spot, or with the whole-cell mean?`
- Q1 chip: `✓ ANSWERED`
- Q1 rule line: `RULE — at a fixed evaluation target, local labels must beat global by more than the paired-difference CI, controls intact (pre-registered 2026-07-14, §6).`
- Q1 numbers line: `Δ at fixed T_local +0.216 [+0.195, +0.238] · within-cell Δ +0.311 [+0.287, +0.336] · permuted-label control ρ ≈ 0.04 / −0.03 · holds at ≥4 points (504 cells) and at exactly 5 points (212 cells)`
- Q1 status line: `n = 2,044 cells · 5,239 points · 2.56 points/cell · single batch. Answered, not yet shipped: point_fl / point_xy / point_region reserved, empty at v1.`
- Q1 inset labels: `Δ Spearman ρ (local − global, unitless)` · `at fixed T_local` · `within-cell` · tick `0`
- Q2 question: `What is the canonical per-cell spectrum — preprocess(mean) or mean(preprocess)?`
- Q2 chip: `! OPEN`
- Q2 rule line: `RULE — cross-validated predictive ρ on held-out cells with bootstrap CIs, criterion chosen a-priori; NOT the in-sample ρ that looks best. Tie → the physically-motivated operator.`
- Q2 status line: `Three orders ship today and do not commute (arPLS + L2 are non-linear): analysis_ingest.py preprocess(mean) · nucleus/cytoplasm paired test mean(preprocess) · coprimary.py raw arm. Gates Phase 3; the A/B has not been run.`
- Q3 question: `Is the Raman→stain signal biology, or a cell-size / thickness confound?`
- Q3 chip: `✓ ANSWERED`
- Q3 rule line: `RULE — a morphology-only (cell area) control runs in every arm; Raman must beat it and beat label permutation.`
- Q3 numbers line: `It does: continuous ρ ≈ 0.42, binary AUC ≈ 0.69, both above the morphology-only and permutation controls.`
- Q3 open sub-line: `! Still open — random StratifiedKFold ignores spatial autocorrelation on one slide; the honest number waits for a spatial-block GroupKFold (external review S4).`
- Q4 question: `How many cells, and how many batches, are enough?`
- Q4 chip: `BLOCKED ON DATA`
- Q4 rule line: `RULE — at one batch the between-batch variance is invisible, so no fitted asymptote is drawn: empirical points with wide bootstrap bands, interpolated inside the observed n-range only.`
- Q4 status line: `Unlocks at ≥2 independent batches — independent preps, not extra wells on one plate; the fitted asymptote waits for ≥3. Production batch_id today = the single "batch0". Points-per-cell sweep has range only on dense-grid (OSP) scans (~2–3 points/cell on routine radial).`
- Caveat footer: `Both ANSWERED rows rest on a single batch of Huh7 cells on one coverslip; both are re-tested at batch 2.`
- Takeaway: `All four unknowns already have a decision rule fixed in advance — two are closed by theirs, one waits on an A/B that has not been run, and one cannot be answered until a second independent batch exists.`

**Deliberately omitted**

- The locator inset — mandated omission for Open-Questions figures; the corner stays empty.
- The full six-condition grid of the per-point-FL experiment — it is its own figure; only the two headline Δ values with CIs appear here.
- Every architecture, hyperparameter and fold count of the ML baseline — the takeaway depends on the controls, not the model zoo.
- Cell glyphs, laser spots, plate drawings — a status board that shows physical objects invites the audience to read it as a workflow.
- The `round_id` ↔ `batch_id` reconciliation and the Phase-0 placeholder argument — one clause in the Q4 cell is enough; the detail is a Planning figure.
- Fifth and sixth questions (spatial purity, the two pixel sizes) — they are separate figures in this section and would break the four-row silhouette.

**Data / assets needed**

None — fully text-and-chip, no raster asset. Every value is already verified in the repo:
`RESEARCH_NOTEBOOK.md` (entry **2026-07-14 — Per-point fluorescence co-localization**, lines 4215–4250) ·
`docs/superpowers/specs/2026-07-14-per-point-fl-colocalization-design.md` (§6 decision rule, §9 productionization trigger, line 222 primary metric) ·
`src/raman/session/raman_dataset.py` (docstring 17–19; fields 61–63) ·
`docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md` (Part 0 items 3, 3a, 4, 5; Part I row 4; Part II P0 item 4) ·
`docs/superpowers/specs/2026-07-15-ml-tab-design.md` (§9 honesty guard, line 140; line 24 baseline numbers) ·
`docs/planning/EXTERNAL_REVIEW_2026-07-13.md` (finding S4, line 142) ·
`docs/planning/REVIEW_FINDINGS.md:174` ·
`experiments/livedead_ml_experiment.py:134, 155–163, 217–226` · `experiments/README.md:57–59` ·
`src/raman/analysis/analysis_ingest.py:149` · `src/raman/analysis/batch_grouping.py:19`.
Presenter must confirm only one thing before the talk: whether the Q2 aggregation A/B has been run since 2026-07-20 — if it has, Q2's chip changes to ANSWERED and its numbers replace the blocker line.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in status board on white `#FFFFFF`, Inter throughout, machine strings in JetBrains Mono. Top-left title at 28 pt: "The four open questions, each with the pre-registered rule that closes it"; top-right "F109" over "OPEN QUESTIONS" in 13 pt `#5B6572`. Three column headers at 20 pt `#1F2937`: "The question" (x 0.55–3.45 in), "Status" (3.60–5.30), "Evidence, or the pre-registered rule that closes it" (5.45–12.78), with a 1 px `#C7CDD6` rule beneath. Four stacked rows, each 1.15 in tall, filled `#F5F7FA`, 1 px `#C7CDD6` hairlines, and a 3 px left accent bar. Rows 1 and 3 carry a solid `#0F766E` chip with a white ✓ reading "ANSWERED" and a teal accent bar; row 2 carries a white chip with a 1.5 px `#C0392B` outline, red "!" and the word "OPEN"; row 4 the same outlined chip filled with vertical `#98A1AC` hatch reading "BLOCKED ON DATA"; rows 2 and 4 have crimson accent bars. Column 3 holds one 16 pt rule line and two 13 pt `#5B6572` detail lines per row. Inside row 1, right side, a 2.55 × 0.62 in mini plot: axis "Δ Spearman ρ (local − global, unitless)", ticks 0/0.1/0.2/0.3, two filled `#6A3D9A` dots with whiskers at 0.216 [0.195, 0.238] and 0.311 [0.287, 0.336]. Bottom: a 3 px `#0F766E` rule with a one-sentence takeaway at 20 pt. No shadows, gradients, icons or legends; bottom-right corner left empty.

---

### F110 — What would falsify this platform - and the gate that already fired

**Section:** Open Questions · **Priority:** core · **Type:** two-panel: left = standing falsifiers with their pre-registered thresholds; right = the failed band-score gate with its measured numbers

**Why this figure exists**
By this point in the talk the audience has seen a working desktop platform, a ρ ≈ 0.42 Raman→stain result and a lot of infrastructure, and the honest question in their heads is "what result would make you stop?" Without this slide the deck reads as a demo with a risk list appended; with it, every headline claim is paired with a specific observation that would kill it, at a threshold fixed before the data. Crucially, the answer is not hypothetical: on 2026-07-19 a pre-registered biological positive control on the band-score axes predicted a *positive* nuclear nucleic-acid delta, measured a significant *negative* one, and the feature was recorded as not validated and left unmerged. Showing a gate that actually fired — with its effect size, its interval and its post-mortem — converts "we have controls" from a claim into a demonstrated behaviour. It also introduces the L2-closure trap, which constrains every band-level claim later in the deck.

**The one takeaway**
*Every platform claim has a pre-registered observation that would kill it — and one of those gates has already fired and shelved a fully built feature.*

**What it must show**

Panel A — four standing falsifiers, each with a pre-registered threshold and a build-status chip:

- **F1 Generalization.** "ρ collapses toward chance under leave-one-batch-out." Today's ρ ≈ 0.42 / ROC-AUC ≈ 0.69 are **within-batch only, single batch** (`experiments/README.md:57–59`). The split choke-point is specified to **refuse to emit a "generalization" metric when `n_batches == 1`** (program plan A1, `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md:72–88`). Status: **NOT RUNNABLE — n batches = 1**.
- **F2 Size confound.** "The morphology-only (cell area) arm matches the spectral model." Control is *built and run*: `experiments/livedead_ml_experiment.py:21` (`morphology-only  cell AREA only — the "is the Raman even needed?" control`), returned at lines 208 and 247. Result: Raman beat it (`experiments/README.md:57–59`). The morphology-only arm's own ρ is **[PLACEHOLDER — presenter to supply]** (not recorded in the repo). Status: **BUILT · PASSED (within batch)**.
- **F3 Stain artifact.** "The two-test gate flags the model's top bands as present-in-stained / absent-in-unstained." Per-wavenumber permutation-**FDR** detection **+** per-wavenumber **equivalence (TOST)** at a pre-registered **Δ = 0.2 × per-wavenumber biological SD**, giving a 4-state verdict map in which an underpowered fixture must return *inconclusive*, never *clean* (plan task **4.M1**, same file lines 482–486). Primitives exist (`group_stats.equivalence_test`, `paired_equivalence_test`, `group_stats.py:224, 302`); the gate itself is **SPECIFIED, NOT BUILT**.
- **F4 Operator dependence.** "The `preprocess(mean)` vs `mean(preprocess)` A/B flips the Group-Stats significance masks." ρ ≈ 0.42 was measured under `preprocess(mean)`; arPLS and L2 do not commute (plan **A15**, lines 417–424). Status: **SPECIFIED, NOT BUILT**.

Panel B — the gate that fired (all numbers from `RESEARCH_NOTEBOOK.md:1218–1314`, entry *"Band-score axes: real-data validation gate — the biological positive control FAILED"*):

- Pre-registered prediction (spec §6, `docs/superpowers/specs/2026-07-19-band-score-axes-design.md:205–207`): the **nucleic-acid-associated score is higher in nuclear than in cytoplasmic points of the same cell**; if it fails "the axes ship disabled or not at all".
- Measured mean paired Δ (nuclear − cytoplasm), band score in L2-normalised units (unitless), bootstrap 95 % CI, n_boot = 2000; **n = 259 paired cells** (1785 of 2044 cells excluded as single-region), 400 nuclear vs 4839 cytoplasm points:
  - protein-associated **+0.001449** [+0.00119, +0.00172], rank-biserial **+0.647**, FWER **no** (FDR only; max-null threshold 0.001643)
  - lipid-associated **+0.009486** [+0.00828, +0.01065], rank-biserial **+0.877**, FWER **yes**
  - **nucleic-acid-associated −0.005435** [−0.00610, −0.00473], rank-biserial **−0.892**, FWER **yes** ← wrong sign
- Closure-immune companion: **Δ(lipid ÷ protein) = +0.504** [+0.397, +0.611], rank-biserial **+0.606**, FWER-significant, **n = 258 paired cells**. Provably invariant to the L2 scale factor (spec decision D6).
- The trap: the three class deltas **sum to +0.0055** — L2 normalisation imposes compositional closure, so a rise in one class mechanically depresses another.
- Verdict recorded: **do not ship the axes as validated.** Correction to the source brief: the feature was **fully built and reviewed on branch `feat/band-score-axes` (17 commits, 1828 tests green) and NOT merged** — it was never a shipped feature. Only the lab record and the audit figure reached `main` (`RESEARCH_NOTEBOOK.md:1178–1184`).
- Post-mortem line: not a code defect — no coordinate-frame bug, labelling faithful (7.6 % nuclear points vs 8.7 % nuclear area fraction); the control's premise was wrong, because "nucleic-acid-associated" bands report RNA as well as DNA and cytoplasm is dense with ribosomal RNA (`RESEARCH_NOTEBOOK.md:1332–1356`).
- Raw p for all three classes sits at the permutation resolution floor (n_perm = 10 000): report as **p < 1e-4**, not "= 1e-4".

**Layout**

Standard frame: TITLE band at top-left, `F110` in ANNOTATION mono top-right above the right-aligned section tag `OPEN QUESTIONS`. BODY from y = 1.30 in to y = 6.55 in. **No locator inset** (Open Questions) — the bottom-right 2.60 × 0.52 in stays empty. TAKEAWAY strip from y = 6.65 in.

Two panels, 5 + 7 columns. **Panel A** at x = 0.55 in, width 4.90 in, full body height. **Panel B** at x = 5.75 in, width 7.03 in. Panel letters `A` and `B` at HEAD size, outside each panel's top-left corner.

Panel A (≈40 % of body width) is a five-row ledger, rows ~0.86 in tall, separated by 1 px `RULE` hairlines. Each of rows 1–4 carries: a left 4 px accent bar; the falsifier name in LABEL weight 500 (`Generalization`, `Size confound`, `Stain artifact`, `Operator dependence`); one line of ANNOTATION giving the kill threshold; and a right-aligned status chip in ANNOTATION caps with the architecture-block BUILD-STATUS stripe beneath it (solid = built, vertical hatch = specified-not-built). Row 5 is visually different: a `PROBLEM` badge (0.26 in filled square, white `!`), the words `Band-score axes gate` and `FIRED — 2026-07-19`, and a 2 px `INK` causality arrow with a solid triangular head exiting the row's right edge into Panel B. Reading order is strictly top-to-bottom in A, then A-row-5 → B.

Panel B (≈58 %) is two stacked dot-and-interval charts sharing a left label column but **not** an x-axis (the units differ; say so).
- **B-top** (occupies the upper ~62 % of the panel): horizontal, three rows top→bottom = `protein-associated`, `lipid-associated`, `nucleic-acid-associated`. x-axis title `Δ band score, nuclear − cytoplasm (L2-normalised, unitless)`, range −0.008 to +0.012, ticks at −0.008, −0.004, **0**, +0.004, +0.008, +0.012. A 1 px `RULE` vertical zero line, labelled `0`. Each row: a horizontal 95 % CI whisker plus a marker at Δ. No top/right spines, no gridlines. Above the nucleic-acid row, a short dashed 2 px `PROBLEM` arrow pointing **right** (the predicted direction) with an `✕` at its midpoint and the label `Pre-registered: Δ > 0`.
- **B-bottom** (lower ~28 %, separated by a 1 px `RULE` hairline and 0.18 in padding): one row, `lipid ÷ protein ratio`, own x-axis `Δ lipid ÷ protein ratio (unitless)`, range 0 to +0.7, ticks 0, +0.2, +0.4, +0.6, zero line at 0. One marker at +0.504 with its CI whisker.
- Effect sizes ride at the right end of each row in ANNOTATION: `rb +0.647`, `rb +0.877`, `rb −0.892`, `rb +0.606`.

Maximum 6 primary objects in A, 8 in B.

**Color & style application**

- `PROBLEM` `#C0392B` — the fired-gate badge in A row 5, the struck-out `Pre-registered: Δ > 0` arrow and its `✕`, and the `GATE FAILED` chip in B. Also the 3 px left rule of the TAKEAWAY strip (crimson is the figure's dominant semantic colour). Never a data marker here.
- `SIG` `#6A3D9A` — filled disk + solid CI whisker for the three rows that pass the **max-statistic FWER** rule (lipid, nucleic-acid, ratio). `NS` `#BFC6CF` — open ring, 1 px `NEUTRAL-3` stroke, for the protein row, with the direct text `FDR only` beside it (redundant encoding: fill state + text, never colour alone).
- `SOFTWARE` `#46618C` — the 4 px accent bar and the solid BUILD-STATUS stripe on the F2 row (built control). `NEUTRAL-3` `#98A1AC` with **vertical hatch** — the stripes on F1, F3, F4 (specified, not built), matching motif 11.
- `INK` `#1F2937` type and the A→B causality arrow; `INK-2` `#5B6572` for thresholds, units, ticks, the closure note and the `[PLACEHOLDER — presenter to supply]` string. `RULE` `#C7CDD6` hairlines, zero lines and row separators; `PANEL` `#F5F7FA` panel fills, 1 px `RULE` border, no shadow.
- Motifs reused: problem badge (§6.8), struck-out/forbidden path (§6.7), causality arrow (§6.7), architecture-block BUILD-STATUS stripe (§6.11).
- No `RAMAN-532`, no `FL1`/`FL2`, no `CELL-EDGE`, no `NUCLEUS`, no gradients, no icons. Green and crimson never encode the two arms of one contrast — there is no green in this figure.

**Annotations & callouts**

- Title: `What would falsify this platform — and the gate that already fired`
- Section tag: `OPEN QUESTIONS` · ID: `F110`
- Panel A head: `Standing falsifiers — thresholds fixed in advance`
- A rows (name / threshold / chip):
  - `Generalization` / `ρ collapses toward chance under leave-one-batch-out. Today: ρ ≈ 0.42, ROC-AUC ≈ 0.69 — within batch only.` / `NOT RUNNABLE — n batches = 1`
  - `Size confound` / `Morphology-only (cell area) arm matches the spectral model.` / `BUILT · PASSED` + sub-line `morphology-only ρ = [PLACEHOLDER — presenter to supply]`
  - `Stain artifact` / `Two-test gate flags top bands as present-in-stained / absent-in-unstained. Permutation-FDR + TOST, Δ = 0.2 × per-wavenumber biological SD.` / `SPECIFIED, NOT BUILT`
  - `Operator dependence` / `preprocess(mean) vs mean(preprocess) flips the Group-Stats significance masks.` / `SPECIFIED, NOT BUILT`
  - Row 5: `Band-score axes — nuclear nucleic-acid control` / `FIRED — 2026-07-19`
- Panel B head: `The gate that fired: nuclear vs cytoplasm, paired within cell`
- B sub-head (ANNOTATION): `n = 259 paired cells · 400 nuclear vs 4839 cytoplasm points · 10 000 sign-flips · p < 1e-4 (permutation floor)`
- B-top row labels: `protein-associated`, `lipid-associated`, `nucleic-acid-associated`
- Beside protein row: `FDR only — fails max-stat FWER`
- On the nucleic-acid row: `−0.005435 [−0.00610, −0.00473]` and `rb −0.892`
- Struck arrow label: `Pre-registered: Δ > 0`
- Chip under B-top, in `PROBLEM`: `GATE FAILED — do not ship the axes as validated`
- B-bottom row label: `lipid ÷ protein ratio` with sub-line `norm-invariant (D6) — immune to L2 closure`; value `+0.504 [+0.397, +0.611]`, `n = 258 paired cells`
- Closure note under B-bottom, ANNOTATION `INK-2`: `The three Δ sum to +0.0055 — L2 normalisation closes the composition: one class up pushes another down.`
- Post-mortem note, ANNOTATION `INK-2`, bottom of B: `Not a code defect: no frame bug, labelling faithful (7.6 % nuclear points vs 8.7 % nuclear area). The premise was wrong — nucleic-acid bands report RNA as well as DNA.`
- Provenance line, ANNOTATION mono `INK-2`, bottom-left of B: `RESEARCH_NOTEBOOK.md · 2026-07-19 · branch feat/band-score-axes, not merged`
- TAKEAWAY: `Every claim here has a pre-registered observation that would kill it — and one of those gates has already fired.`

**Deliberately omitted**

- The kernel-overlap / D1 correlation numbers (0.1089, −0.2493, +0.9275) — a different finding, belongs to the band-assignment figure.
- The nucleus-mask quality statistics (8366 components, 46.5 % outside cells) — audited and ruled out as the cause; carrying them invites a debugging tangent.
- Median point scores and IQRs — the deltas and intervals already carry the claim.
- Asterisk ladders and exact p-values — the deck's rule is the SIG/NS encoding plus the interval, and the p sits at a floor anyway.
- Any locator inset — Open Questions figures carry none.

**Data / assets needed**

None — the figure is fully typesettable from verified repo text. Sources: `RESEARCH_NOTEBOOK.md:1218–1314` (measured tables, gate decision, ratio) and `:1178–1216`, `:1332–1356` (shelving and post-mortem); `experiments/README.md:57–59`; `experiments/livedead_ml_experiment.py:19–27`; `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md:72–88, 417–424, 482–486`; `docs/superpowers/specs/2026-07-19-band-score-axes-design.md:1–9, 205–207`, decision D6 at line 62. The run artifact `out/gate/band_scores_diagnostic.json` is **not tracked in the repo** (`out/` is untracked and the scenario lives on the unmerged branch) — presenter need not supply it, but must supply the morphology-only control's ρ if that placeholder is to be filled.

**Prompt for a graphics AI**

Draw a flat, 13.333 × 7.5 in light slide, Inter throughout, white `#FFFFFF` background. Title top-left, 28 pt: "What would falsify this platform — and the gate that already fired"; top-right "F110" above "OPEN QUESTIONS" in `#5B6572`. Two panels filled `#F5F7FA` with 1 px `#C7CDD6` borders: left 4.90 in wide, right 7.03 in. Left panel "Standing falsifiers — thresholds fixed in advance" is a five-row ledger split by hairlines; rows 1–4 read "Generalization", "Size confound", "Stain artifact", "Operator dependence", each with one grey 13 pt threshold line and a right-aligned status chip over a 4 px status stripe — solid `#46618C` for the built one, vertical-hatched `#98A1AC` for the three unbuilt. Row 5 has a crimson `#C0392B` badge with a white "!" reading "Band-score axes — FIRED 2026-07-19", and a dark `#1F2937` arrow into the right panel. Right panel: horizontal dot-and-95 %-CI chart, x = "Δ band score, nuclear − cytoplasm (L2-normalised, unitless)", −0.008 to +0.012, zero line labelled; rows protein-associated (open grey ring, +0.001449, "FDR only"), lipid-associated (filled purple `#6A3D9A`, +0.009486), nucleic-acid-associated (filled purple, −0.005435, "rb −0.892"), plus a dashed crimson right-pointing arrow with an ✕ labelled "Pre-registered: Δ > 0" and a crimson chip "GATE FAILED — do not ship the axes as validated". Beneath, a separate one-row axis "Δ lipid ÷ protein ratio (unitless)" 0 to +0.7 with a purple marker at +0.504 [+0.397, +0.611]. No 3D, no shadows, no icons, no gradients.

---

### F111 — Single-cell purity: the 1.3 um laser footprint against the cell boundary

**Section:** Open Questions · **Priority:** core · **Type:** to-scale annotated schematic over a real cell outline: eroded safe region, Airy disk drawn at true diameter at a boundary point and an interior point

**Why this figure exists**

Every downstream claim in this platform — the FL gate, the group statistics, the virtual-staining model — inherits one unstated premise: *this spectrum came from one cell and nothing else.* A microscopy-literate audience will do the arithmetic in their heads during the acquisition slides (532 nm, NA 0.5, so about 1.3 µm) and then wait to see whether the platform knows it. This is the only figure that draws the footprint at true size against a real boundary instead of asserting purity in words. It also concedes the honest gap in one breath: the geometric margin is enforced and tested, the per-point PSF-weighted purity number is not computed anywhere, and the primitive that would compute it is already built and simply never called for purity. Without this slide, the first hostile question lands on the weakest unstated assumption in the talk and the presenter answers it improvised.

**The one takeaway**

*The diffraction-limited spot is 1.30 µm across, so "one spectrum, one cell" is protected today by a geometric edge margin — never measured.*

**What it must show**

- **The spot diameter, at true scale, with its derivation.** `Ø = 1.22·λ/NA` computed in `_laser_spot_diam_um()` (`src/raman/targeting/targeting_registration.py:65-68`); λ = 532 nm from `configs/config.yaml:23` (`laser_nm: 532`); NA 0.50 is the 20× default in the objective picker, 50× / NA 0.55 is the only other entry (`src/raman/targeting/targeting_window.py:2033-2034`, `2045`). **1.22 × 0.532 µm / 0.50 = 1.298 µm → 1.30 µm.** The value is pinned in the `targeting_setup` tree golden as the literal string `532 nm spot Ø 1.30 µm  (1.7 px)` (`RESEARCH_NOTEBOOK.md:6751-6754`). The 1.7 px comes from **0.765 µm/px**, that session's own landmark fit (same lines). DERIVED for the alternate objective: 1.22 × 0.532 / 0.55 = **1.18 µm** at 50× / NA 0.55.
- **Two real point classes, both drawn at Ø 1.30 µm.** The sparse sampler returns the centre point first — "the interior-most / thickest point, a reasonable nucleus proxy … The centre point is always `points[0]`" — plus spokes toward the edge (`src/raman/imaging/cell_sampling.py:1-23`). Default `points_per_cell: 5` (`configs/config.yaml:180`); the figure draws only two of them.
- **The eroded safe region, with the real rule.** `edge_margin_px = max(2.0, 0.07 × R_eq)` where `R_eq = sqrt(mask.sum()/π)` (`src/raman/imaging/cell_sampling.py:196-199`), enforced "so a finite laser spot stays inside one cell — protects single-cell purity" (`cell_sampling.py:15-16`). DERIVED: at 0.765 µm/px the 2.0 px floor is **1.53 µm**; the fractional term only overtakes the floor above `R_eq ≈ 28.6 px ≈ 21.9 µm`.
- **What the margin actually buys.** DERIVED: 1.53 µm margin − 0.65 µm spot radius = **0.88 µm clearance** between the footprint edge and the cell boundary at the most extreme legal point. Dense-grid equivalent: `grid_edge_margin_um: 1.5` (`configs/config.yaml:200`) − 0.65 = **0.85 µm**.
- **The independence rule, as a ratio not a distance.** `spot_ratio(spacing_um, spot_diam_um) = spacing / spot Ø` (`src/raman/targeting/sensor_placement.py:119-125`); the panel warns below 2.0 with the literal text "points below ~2× re-measure the same optical volume" (`src/raman/targeting/targeting_sensor_placement.py:497-500`). DERIVED from `grid_spacing_um: 3.0` (`configs/config.yaml:197`): **3.0 / 1.298 = 2.3×**.
- **The worst case the rules allow.** `min_cell_area_um2: 40.0` (`configs/config.yaml:178`) → `R_eq = 3.57 µm`. DERIVED: with the 1.53 µm floor margin the safe radius is 2.04 µm, so **67 % of the smallest accepted cell's area is eroded away** and the spot is 36 % of that cell's diameter.
- **The margin bug, with its badge and its fix.** The dense grid mask "was not False-padded on its min-x/min-y sides, so `distance_transform_edt` overestimated edge distance there and the edge-margin erosion silently failed on flat left/top cell edges (a single-cell-purity violation reproduced on a thin rectangle)" (`RESEARCH_NOTEBOOK.md:2135-2138`, entry `2026-07-18 — Optimal Sensor Placement experiment (Phase 1…)`). Found by a **5-agent adversarial review of the Phase 1 seams**, fixed at `src/raman/imaging/grid_sampling.py:155-162`, guarded by `test_edge_margin_applied_on_all_four_sides_of_a_thin_rect` (`src/raman/imaging/test_grid_sampling.py:144-157`). **CORRECTION to the source material:** it was caught in review inside the same landing entry, not shipped to a user; and the *sparse* path was never affected — `sample_cell_points` already padded (`cell_sampling.py:240`).
- **CORRECTION — the footprint primitive is BUILT, not merely specified.** `fl_over_spot(point_xy, fl_images, radius_px, weight="flat"|"airy")` exists at `src/raman/imaging/cell_geometry.py:169-212`, uses the true Airy profile `[2·J₁(v)/v]²` with `v = 3.8317·r/radius_px`, carries 8 co-located tests (`test_cell_geometry.py:108-161`) and one caller, `experiments/pointfl_colocalization_experiment.py:321-322`. Contrast the older sampler `fl_at_point()` — a median over a fixed 3×3-px box, "a noise-robustness window, *not* the physical laser spot" (`cell_geometry.py:149-153`; design spec §3).
- **What is genuinely missing.** "**PSF-weighted single-cell purity score** — the footprint ∩ neighbor/background overlap, for filtering/weighting the ML dataset" sits under §10 *Out of scope / future* of `docs/superpowers/specs/2026-07-14-per-point-fl-colocalization-design.md:384-385`; the companion Raman QC third is "footprint ∩ cell / footprint" (`:380-381`). VERIFIED: a repo-wide grep finds no purity computation, only these doc lines and margin comments. **No per-point purity value exists anywhere in this repo.**
- **Any quantity about how often purity is violated is `[PLACEHOLDER — presenter to supply]`** — it has not been measured, by definition of the gap this figure names.

**Layout**

Standard frame: TITLE band at top-left, `F111` in ANNOTATION mono top-right with the section tag `OPEN QUESTIONS` on the baseline beneath it, body y = 1.30 → 6.55 in, TAKEAWAY strip from y = 6.65 in. **No locator inset** — Open-Questions figures omit it and the bottom-right space stays empty.

Two columns on the 12-column grid, 0.22 in gutter. **Panel A** = cols 1–6 (6.02 in wide), full body height. **Panel B** = cols 7–12, y 1.30 → 4.20 in. **Panel C** = cols 7–12, y 4.46 → 6.55 in. Reading order A → B → C. Panel letters at HEAD size outside each panel's top-left corner.

**Panel A — "The footprint against a real cell outline"** (≈48 % of body area). Drawn at **exactly 0.100 in per µm**, so the panel field is ~60 × 52 µm. If the supplied outline exceeds 50 µm across, drop to 0.070 in/µm and update the scale-bar label — never rescale the footprint independently.
- One real cell outline, closed, centred, occupying ~70 % of the panel height.
- Between the outline and a dashed inner contour, the **eroded rim** filled flat `NEUTRAL-1`; rim width = 1.53 µm = **0.153 in** at panel scale. Cell interior inside the dashed contour filled `BF` fill.
- **Two green footprint disks, each exactly 0.130 in across** (= 1.30 µm): one at the cell's interior-most point (`points[0]`, the centre), one sitting tangent to the dashed contour on a spoke — the closest a point may legally sit.
- A horizontal dimension line beneath the interior disk, `Ø 1.30 µm`, with leader ticks at the true disk edges.
- Scale bar, bottom-left inside the panel: 1.00 in long, labelled `10 µm`, 3 px `INK-2`.
- A 1 px `RULE` rectangle, 1.0 × 0.8 in, around the boundary disk and the rim beside it, with two thin `RULE` leader lines running to the top-left and bottom-left corners of Panel B — the magnification link.
- Three ANNOTATION footer lines under the drawing, left-aligned, 0.16 in leading (literal text in *Annotations*).

**Panel B — "The margin at 6×"** (≈26 %). Drawn at **0.600 in per µm** (6× Panel A), so the field is ~10.0 × 4.8 µm. Content, left to right:
- The cell boundary as a single amber arc crossing the panel roughly vertically, interior on the left, background on the right.
- The eroded rim as a `NEUTRAL-1` band **0.92 in wide** (1.53 µm) inboard of the arc, closed by the dashed safe contour.
- The legal boundary footprint: a **0.78 in** green disk (1.30 µm) tangent to the dashed contour. Two `INK-2` dimension lines with arrowheads: contour-to-boundary labelled `Edge margin 1.53 µm`, and disk-edge-to-boundary labelled `Clearance 0.88 µm`.
- The illegal footprint: the same 0.78 in circle drawn in `PROBLEM`, 2 px dashed (`4,3`), no fill, centred **on** the amber boundary so half of it lies in background, with a `✕` at its centre. Problem badge above it, fix badge below it.

**Panel C — "The measurement that does not exist"** (≈20 %). One architecture layer-block, `PANEL` fill, 1 px `RULE` border, split into two stacked rows by a 1 px `RULE` hairline, each row with its own 4 px left accent bar and its own 4 px BUILD-STATUS stripe along its bottom edge.
- Row 1 (top): accent `SOFTWARE`, stripe solid `SOFTWARE`, status word `BUILT` in ANNOTATION caps at the row's bottom-right.
- Row 2: accent `NEUTRAL-3`, stripe vertical-hatched `NEUTRAL-3`, status word `SPECIFIED, NOT BUILT`.
- A single 2 px `INK-2` dataflow arrow with an open 30° V-head runs down the block's left edge from row 1 to row 2, carrying its label in ANNOTATION mono.
- One ANNOTATION caveat line beneath the block.

**Color & style application**

- `CELL-EDGE` `#E8B10A`, 2 px closed stroke — the cellpose cell boundary, in both A and B. Never a fill here.
- `BF` fill `#E9EBEE` — the cell's safe interior; `PANEL` `#F5F7FA` — the background outside the cell.
- `NEUTRAL-1` `#DDE1E7` flat fill — the eroded rim (territory no point may occupy); its inner edge is a 1.5 px `NEUTRAL-3` `#98A1AC` dashed (`4,3`) contour = the safe-region boundary. Neutral, because "off-limits geometry" has no semantic hue.
- `RAMAN-532` `#17A81A` — the laser footprints, drawn as the §6.3 laser-spot glyph: filled disk at the true 1.3 µm diameter with a 1 px `PAPER` `#FFFFFF` halo ring. Both are *acquired* points, so both are solid-filled with no stroke.
- `PROBLEM` `#C0392B` — the illegal footprint (2 px dashed, unfilled, `✕` at midpoint) and the §6.8 problem badge. Green and crimson never encode two arms of one contrast here: the crimson object is struck out and unfilled, the green ones are solid disks, and they differ in position relative to the boundary.
- `FIX` `#0F766E` — the §6.9 fix badge, a filled chip with a white `✓` and the word `FIXED`. It appears only as a chip, never as an area fill, so it cannot be confused with `NUCLEUS` cyan (which is absent from this figure).
- `SOFTWARE` `#46618C` — Panel C row 1 accent bar and its solid BUILT stripe; `NEUTRAL-3` `#98A1AC` vertical hatch — row 2's SPECIFIED-NOT-BUILT stripe (§6.11).
- `INK` `#1F2937` — panel headings, dimension-line labels at LABEL weight, takeaway. `INK-2` `#5B6572` — dimension lines themselves, units, footer provenance, the placeholder string.
- Takeaway strip left rule, 3 px, in `RAMAN-532` — the laser spot is the figure's dominant semantic object.
- Machine strings (`fl_over_spot(...)`, module basenames, test name) in **JetBrains Mono** at the surrounding step. Everything else Inter. Real Unicode throughout: `µm`, `Ø`, `∩`, `J₁`, `≈`, `×`.
- Motifs reused: cell glyph (§6.1, but here a *real* outline, not the idealised blob), laser-spot glyph at true scale (§6.3), problem badge (§6.8), fix badge (§6.9), architecture layer-block with build-status stripe (§6.11), dataflow arrow (§6.7).
- Grayscale check: amber outline (L*≈75), green disks (L*≈58), crimson dashed ring (L*≈46) differ in lightness *and* in fill state *and* in stroke style — the panel survives conversion to 8-bit grey.

**Annotations & callouts**

- Title: `Single-cell purity: the 1.3 µm laser footprint against the cell boundary`
- Figure ID / section tag: `F111` · `OPEN QUESTIONS`
- Panel A heading: `A  The footprint against a real cell outline — drawn to scale`
- In-place labels, Panel A: `Cell boundary` (on the amber outline) · `Eroded safe region` (inside the dashed contour) · `Edge margin — no point may land here` (on the rim) · `Centre point (points[0])` (interior disk) · `Closest a point may legally sit` (boundary disk)
- Dimension callout, Panel A: `Ø 1.30 µm` with a second ANNOTATION line beneath: `1.22 × 532 nm / NA 0.50 = 1.298 µm  ·  1.7 px at 0.765 µm/px  ·  50× / NA 0.55 → 1.18 µm`
- Scale bar label: `10 µm`
- Panel A footer, three ANNOTATION lines:
  1. `Sparse sampler: margin = max(2.0 px, 0.07 × R_eq) → 1.53 µm at the 2 px floor   cell_sampling.py:196-199`
  2. `Dense grid: margin 1.5 µm, pitch 3.0 µm = 2.3 × spot Ø; the panel warns below 2×   config.yaml:197,200 · sensor_placement.py:119`
  3. `Worst case allowed: at the 40 µm² debris cutoff (R_eq 3.57 µm) the floor margin erodes 67 % of the cell's area   config.yaml:178`
- Panel B heading: `B  The margin at 6× — what the rule actually buys`
- Panel B dimensions: `Edge margin 1.53 µm` · `Clearance 0.88 µm` · `Ø 1.30 µm`
- Panel B problem badge: `!` + `Erosion silently failed on flat left/top edges`; sub-line: `distance_transform_edt read an unpadded mask → edge distance overestimated   grid_sampling.py:155-162`
- Panel B fix badge: `✓ FIXED`; sub-line: `Caught in a 5-agent adversarial review, 2026-07-18 · guard: test_grid_sampling.py:144`
- Panel C heading: `C  The measurement that does not exist`
- Panel C row 1: title `cell_geometry.fl_over_spot(point_xy, fl_images, radius_px, weight)` · role `Samples over the physical footprint; Airy weight [2·J₁(v)/v]², v = 3.8317·r/R` · status `BUILT`
- Panel C row 2: title `Per-point single-cell purity score` · role `footprint ∩ cell / footprint, PSF-weighted, one value per point` · status `SPECIFIED, NOT BUILT`
- Panel C arrow label: `same primitive — never called for purity`
- Panel C caveat: `No per-point purity value exists in this repo. Fraction of points below any purity threshold: [PLACEHOLDER — presenter to supply]`
- Takeaway strip: `The spot is 1.30 µm across, so "one spectrum, one cell" is protected today by a geometric edge margin — never measured.`

**Deliberately omitted**

- The nucleus glyph — this figure is about the outer boundary, and cyan inside the cell would compete with the footprint disks.
- A neighbouring cell touching the boundary — it would imply a measured contamination rate the repo does not have.
- The full 5-point sampling pattern (`points_per_cell: 5`) — two points carry the interior-vs-boundary contrast; three more are decoration.
- A rendered Airy intensity falloff inside the disk — a radial ramp reads as a glow at this size and the profile is not the takeaway; it is named in Panel C text instead.
- The z-axis / confocal depth-of-field — a second dimension of purity, honest but a second figure.
- The locator inset — Open-Questions figures carry none; the space stays empty.

**Data / assets needed**

1. **One real cell outline**, as an (N, 2) pixel-coordinate polygon, from the presenter's own session (the day-0 file `Save_Session_21_Date_7_7_26.zip`, not in git) after *Segment cells* in Targeting Setup. Either export the outline array or trace it from a BF crop; it must be a genuine cellpose outline, not a drawn blob, and it must be stated which cell it is. The rest of the geometry (rim width, disk diameters, clearances) is fully determined by the repo constants above once `0.765 µm/px` is used.
2. Optionally, the BF crop underneath the outline at ≥300 ppi with a 1 px `RULE` border — but the schematic works without it and is cleaner without it.
3. Nothing else. Every number in the figure is either in `configs/config.yaml`, `RESEARCH_NOTEBOOK.md:6751-6754`, or arithmetic on those two.

**Prompt for a graphics AI**

Draw a flat vector 16:9 slide, 13.333 × 7.5 in, white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left: "Single-cell purity: the 1.3 µm laser footprint against the cell boundary"; "F111" and "OPEN QUESTIONS" top-right in `#5B6572`. Left half, Panel A, drawn at 0.100 in per µm: one irregular closed cell outline stroked 2 px amber `#E8B10A`, filled `#E9EBEE`; a 0.153 in inner rim filled `#DDE1E7` bounded by a 1.5 px dashed `#98A1AC` contour, labelled "Edge margin — no point may land here" and "Eroded safe region". Place two solid green `#17A81A` disks exactly 0.130 in across with 1 px white halo rings: one at the cell centre ("Centre point (points[0])"), one tangent to the dashed contour ("Closest a point may legally sit"); dimension line "Ø 1.30 µm". Add a 1.00 in scale bar labelled "10 µm". Right top, Panel B, same scene at 6×: dimension arrows "Edge margin 1.53 µm" and "Clearance 0.88 µm", plus a 2 px dashed crimson `#C0392B` unfilled circle with an ✕, straddling the amber boundary, badged "!" and a teal `#0F766E` "✓ FIXED" chip. Right bottom, Panel C: a two-row `#F5F7FA` block with `#46618C` "BUILT" and hatched grey "SPECIFIED, NOT BUILT" status stripes. Bottom takeaway strip with a 3 px green left rule.

---

### F112 — Two pixel sizes that disagree by 2x, and nothing reconciles them

**Section:** Open Questions · **Priority:** supporting · **Type:** schematic fan-out: two labelled source boxes with arrows to their specific consumers, discrepancy marked on the gap

**Why this figure exists**

The audience has just watched the previous figure put a 1.3 µm laser footprint against a cell boundary and compute a per-spot purity, and the very next question in a metrologist's head is "what sets the pixel scale you did that in?" The honest answer is that the app carries two, and they disagree: a scale fitted from 40 landmarks on the real day-0 session (0.7566 µm/px) and a hardcoded default in a hidden spin box (0.363 µm/px). They are not alternatives that one code path picks between — each one silently owns a *different* set of downstream consumers, so cell areas in µm² come from the fitted value while the on-screen scale bar comes from the typed one. Said as a sentence in a talk this sounds like a tidy-up item; drawn as a fan-out it is immediately obvious that a figure exported from the app can carry a scale bar contradicting its own axis units, and that no assertion, warning, or sync anywhere in `src/` would catch it. The figure also names the way out, because the comparison primitive already exists in the codebase — it is just wired to a different pair of numbers.

**The one takeaway**

*Two pixel sizes, 2.08× apart, feed different consumers — and no code path compares them.*

**What it must show**

- **Source A — FITTED.** `0.7566 µm/px`, computed as `um_per_px = abs(cal.transform.a)` and published to `AppState` as soon as ≥3 complete landmarks exist. Source: `targeting_registration.py:187` (compute), `:211` (publish). Fit itself is `landmark_fit.fit_pixel_to_stage` (pure, Qt-free).
- **Provenance chip on Source A.** `40 complete landmarks · fit RMS 2.21 µm · Save_Session_21_Date_7_7_26.zip` — verified, `RESEARCH_NOTEBOOK.md:2921` (table row) and the 2026-07-17 entry above it.
- **Source B — TYPED.** `0.363 µm/px`, a **hidden** `QDoubleSpinBox` created with `setValue(0.363)` and `setVisible(False)`; its own comment says the default "reflects the calibrated ~0.363 µm/px" and that the widget is kept only so session save/restore and existing `.value()` reads work. Source: `targeting_window.py:1054–1066` (value at `:1063`).
- **The gap marker.** `2.08×` (`0.7566 / 0.363 = 2.084`) and `4.34×` on any area computed as `pixels × scale²` (`2.084² = 4.344`). Derived from the two verified repo numbers.
- **Consumers of the FITTED value (three rows).** (1) Cell area in µm²: `area = area_px × um_per_px²` — `analysis_ingest.py:166`. (2) The Explore axis label `Cell Area (µm²)` vs `(px²)` — `analysis_ingest.py:139`, `:167`. (3) Laser-spot overlay radius and fit-error-circle radius, both in BF px — `targeting_registration.py:70–76` and `:217`.
- **Consumers of the TYPED value (three rows).** (1) On-screen physical scale-bar length in px, `length_um / pixel_size_um` — `core/scale_bar.py:10–16`, called from `targeting_registration.py:430`. (2) Fallback cell diameter `15.0 / px` used before Cellpose has measured real cells — `targeting_segmentation.py:98–102`. (3) Blank min-distance µm→px in the single-image path, `dist_um = dist_px * pixel_size_um` — `targeting.py:191`. It is also the value persisted into the session manifest as `pixel_size_um` — `targeting_session.py:254`.
- **The missing check.** No assertion, warning, or sync between the two exists anywhere in `src/` — verified by grep: the two names never meet in one comparison. The only scale comparison that runs is **fitted-vs-fitted across acquisition rounds** (`targeting_registration.py:193–210`).
- **The existing primitive.** `verify_inherited_scale(t_ref, t_new, tol)` — `imaging/landmark_fit.py:255–273`, tolerance `landmark_scale_tol: 0.02` in `configs/config.yaml:169`. It is BUILT and already called; it is simply never called on this pair.
- **The consequence, in numbers.** With the default bar length `length_um = 50.0` µm (`scale_bar.py` `default_settings`), the bar is drawn `50 / 0.363 = 137.7 px` long; at the fitted scale those 137.7 px span `137.7 × 0.7566 = 104.2 µm`. A bar labelled "50 µm" spans 104 µm on the same image whose area axis says µm². **Derived** from the two verified constants — label it as derived on the graphic.
- **Two honest unknowns, both must appear as such.** (a) Which value is correct is *not* established anywhere in the repo — the nominal objective/camera pixel size that would settle it is `[PLACEHOLDER — presenter to supply]`. (b) The near-2× ratio invites an overview/binning explanation (`um_per_px` is the landmark/overview-frame scale while `area_px` is counted in full-res pixels — `segment_mosaic.py:406–411`), but that is **INFERRED, not verified**; `fac = 1` on the current single pre-stitched `.tiff` path, so no acquired data is implicated.

**Layout**

Standard 13.333 × 7.5 in canvas. TITLE band at top-left: "Two pixel sizes that disagree by 2×, and nothing reconciles them"; right-aligned section tag `OPEN QUESTIONS` in ANNOTATION caps `INK-2`; `F112` in ANNOTATION mono above it. Body occupies y = 1.30–6.55 in. **No locator inset** — Open-Questions figures carry none; the bottom-right 2.60 × 0.52 in stays empty.

Two-zone split, 4 + 8 columns.

**Left zone (x 0.55–3.85 in), the two sources, stacked.** Source A block sits at y 1.50–2.55 in, Source B block at y 3.30–4.35 in. Each is an architecture layer-block: `PANEL` fill, 1 px `RULE` border, 4 px left accent bar, block width 3.30 in. Inside each, top line = the number at LABEL weight 500 (the one number the figure is about), second line = the mono expression, third line = the ANNOTATION provenance chip.

**The gap, between them (y 2.55–3.30 in, same x span).** A vertical dimension bracket spanning the two block edges, with the ratio set centred to its right at LABEL weight: `2.08×` on the first line, `4.34× on area (µm²)` on the second. Directly beneath the bracket, a 2 px `PROBLEM` **dashed** horizontal arrow that starts at Source A's bottom edge, crosses the gap toward Source B, and carries a `✕` at its midpoint, labelled `no code path compares them`. One ANNOTATION line under that: the near-2× / overview-factor caveat.

**Left zone, bottom (y 4.90–5.75 in).** The guard block, same layer-block geometry, 4 px `SOFTWARE` accent: `landmark_fit.py` in LABEL mono, role line beneath, and a BUILT status stripe. A 2 px `PROBLEM` dashed arrow with a `✕` runs from this block up into the gap region, labelled `not called on this pair`.

**Right zone (x 4.35–12.78 in), the fan-out.** Two consumer columns, each a single trunk arrow that forks into three rows. Consumer group A occupies y 1.35–2.70 in (three rows, each 0.38 in tall, 0.07 in gaps); group B occupies y 3.15–4.50 in with identical geometry. Each row is a plain `PANEL` rectangle with a 1 px `RULE` border, 3.9 in wide, containing one LABEL line (what it computes, with unit) and one ANNOTATION mono line (`module.py:line`). The trunk leaves the source block's right edge as a 2 px `INK-2` dataflow arrow with an open 30° V-head, carrying the payload name in ANNOTATION mono — `state["um_per_px"]` for A, `_pxsz_spin.value()` for B — then forks into three short stubs of the same stroke.

**Right zone, bottom (x 4.35–12.78 in, y 4.90–5.90 in).** The consequence callout: a `PANEL` box with a 3 px `PROBLEM` left rule, containing three short lines (see Annotations). This is the object the eye should land on last.

**Reading order:** number → number → gap ratio → fan right into the two consumer stacks → drop to the consequence box → guard block bottom-left as the "what closes it" beat.

**TAKEAWAY strip** from y 6.65 in, height 0.45 in, 3 px left rule in `PROBLEM` `#C0392B`, sentence in HEAD weight 600 `INK`.

Element count: 8 primary objects (two source blocks, gap marker, two consumer groups, guard block, consequence callout, problem badge).

**Color & style application**

- **Source A (fitted)** — `PANEL` `#F5F7FA` fill, 1 px `RULE` `#C7CDD6` border, 4 px left accent in `SOFTWARE` `#46618C`: it is derived by pure, Qt-free code (`landmark_fit.py`).
- **Source B (typed)** — `PANEL` fill, 1 px `RULE` border, 4 px left accent in `HUMAN` `#A8623C` and body tinted `UI-LAYER` `#EDD9CE`: it is a Qt widget's hardcoded default. This is the §2.4 UI-LAYER convention used exactly as written, and the contrast between the two accents *is* the point — measurement versus interface default.
- **`PROBLEM` `#C0392B`** — the gap ratio type, the two struck-out dashed arrows with their `✕` glyphs (§6.7 forbidden path), the problem badge (§6.8: 0.26 in filled rounded square, white `!`), the consequence box's left rule, and the takeaway strip rule. Nothing else.
- **`FIX` `#0F766E`** — used once, as the BUILT status word and stripe context on the guard block plus the primitive's name; never as an area fill elsewhere in the panel, so it cannot be confused with `NUCLEUS` cyan (which does not appear here at all).
- **`INK` `#1F2937`** type, **`INK-2`** `#5B6572` for units, mono line references, provenance chips, and all dataflow arrows (2 px, open V-head, §6.7).
- **Consumer rows** carry no semantic hue — they are non-semantic categories, so `PANEL` fill + `RULE` border + direct text labels, separated by position (two lanes), per principle 7.
- **Motifs reused:** architecture layer-block with BUILD-STATUS stripe (§6.11), dataflow arrow (§6.7), struck-out/forbidden path (§6.7), problem badge (§6.8).
- **Redundant encoding:** the two sources differ by accent hue *and* by lane position *and* by the mono expression printed in each — colour alone carries nothing. No `RAMAN-532`, `FL1`, `FL2`, `CELL-EDGE`, `NUCLEUS`, or `SIG` appears; there is no data mark in this figure.
- **Dark variant:** `PAPER` `#12161B`, `PANEL` `#1B2129`, `RULE` `#39414B`, `INK` `#EDEFF2`, `INK-2` `#A6AEB8`, `SOFTWARE` `#7C9BC9`, `HUMAN` `#D08A62` with `UI-LAYER` body `#3A2A22`, `PROBLEM` `#E8695B`, `FIX` `#31A79D`. Geometry, dashes, and `✕` glyphs identical.

**Annotations & callouts**

- Title: `Two pixel sizes that disagree by 2×, and nothing reconciles them`
- Problem badge (top-left of body): `!` + `Two scales, no check`
- Source A: `FITTED  0.7566 µm/px` / `um_per_px = abs(cal.transform.a)` / `targeting_registration.py:187, :211 · 40 landmarks, fit RMS 2.21 µm`
- Source B: `TYPED  0.363 µm/px` / `_pxsz_spin.setValue(0.363)  — hidden widget` / `targeting_window.py:1054–1066 · persisted as pixel_size_um`
- Gap bracket: `2.08×` / `4.34× on area (µm²)`
- Gap dashed arrow: `✕  no code path compares them`
- Gap footnote: `Near 2× — an overview/binning factor is the obvious suspect. INFERRED, not verified (segment_mosaic.py:406–411); fac = 1 on the current single-tiff path.`
- Trunk A payload: `state["um_per_px"]` · Trunk B payload: `_pxsz_spin.value()`
- Consumer A rows: `Cell area (µm²) = area_px × um_per_px²` / `analysis_ingest.py:166` · `Explore axis label: Cell Area (µm²)` / `analysis_ingest.py:139` · `Laser-spot & fit-error circle radii (px)` / `targeting_registration.py:70–76, :217`
- Consumer B rows: `On-screen scale bar length (px) = length_um / pixel_size_um` / `scale_bar.py:10–16` · `Fallback cell diameter (px) = 15.0 / px` / `targeting_segmentation.py:98–102` · `Blank min-distance µm→px (single-image path)` / `targeting.py:191`
- Consequence box (three lines): `An exported figure can contradict itself.` / `A bar labelled 50 µm is drawn 137.7 px; at 0.7566 µm/px those pixels span 104.2 µm.` / `derived: 50 ÷ 0.363 × 0.7566`
- Guard block: `landmark_fit.py` / `verify_inherited_scale(t_ref, t_new, tol = 0.02)` / `configs/config.yaml:169` / status word `BUILT`
- Guard dashed arrow: `✕  not called on this pair`
- Which-is-right note, in `INK-2` beneath the consequence box: `Which value is correct is not established in the repo. Nominal objective/camera pixel size: [PLACEHOLDER — presenter to supply]`
- Takeaway strip: `Two pixel sizes, 2.08× apart, feed different consumers — and no code path compares them.`

**Deliberately omitted**

- The full `verify_inherited_scale` docstring and its `ScaleVerification` fields — the figure needs that the primitive exists, not its signature detail.
- The fitted-vs-fitted cross-round warning path (`targeting_registration.py:193–210`) drawn as its own branch — it would read as "there is already a check here" and muddy the takeaway; it is compressed into "wired to a different pair".
- `targeting_sensor_placement.py:271`, a fourth typed-value consumer, because it *prefers* the landmark-fit scale and falls back only when the fit is unavailable — a third behaviour that would need a third lane.
- The perturbation table showing µm/px reproduces to 0.008% (`RESEARCH_NOTEBOOK.md`, 2026-07-17) — true and reassuring about the *fit*, irrelevant to the disagreement between the two sources.
- Any claim about which number is right, and any screenshot of the hidden spin box — the widget is invisible by design, so there is nothing to photograph.

**Data / assets needed**

None — fully schematic; every number above is verified in the repo or explicitly derived from two verified constants. Optional, if the presenter wants it: the nominal objective/camera pixel-size spec for the 50× Zeiss LD EC Epiplan-Neofluar, which is not in the repo and is marked `[PLACEHOLDER — presenter to supply]`. Verified sources, all read-only: `RESEARCH_NOTEBOOK.md:2921`, `src/raman/targeting/targeting_window.py:1054–1066`, `src/raman/targeting/targeting_registration.py:70–76, :187, :211, :217, :425–431`, `src/raman/analysis/analysis_ingest.py:139, :166`, `src/raman/core/scale_bar.py:10–16`, `src/raman/targeting/targeting_segmentation.py:98–102`, `src/raman/targeting/targeting.py:191`, `src/raman/imaging/landmark_fit.py:255–273`, `src/raman/imaging/segment_mosaic.py:406–411`, `configs/config.yaml:169`.

**Prompt for a graphics AI**

Draw a flat 13.333×7.5 in light-background (#FFFFFF) schematic fan-out, Inter type, machine strings in JetBrains Mono, no shadows or 3D. Title top-left: "Two pixel sizes that disagree by 2×, and nothing reconciles them"; "OPEN QUESTIONS" and "F112" small grey (#5B6572) top-right. Left third: two stacked #F5F7FA boxes with 1 px #C7CDD6 borders. Upper box, 4 px #46618C left bar: "FITTED 0.7566 µm/px" then mono "um_per_px = abs(cal.transform.a)" then "targeting_registration.py:187 · 40 landmarks, RMS 2.21 µm". Lower box, 4 px #A8623C left bar and #EDD9CE tint: "TYPED 0.363 µm/px" then mono "_pxsz_spin.setValue(0.363) — hidden widget". Between them a bracket labelled "2.08×" and "4.34× on area (µm²)" in #C0392B, plus a dashed #C0392B arrow with an ✕ reading "no code path compares them". From each box a 2 px grey open-headed arrow fans right into three bordered rows: upper = cell area µm², Explore axis label, laser-spot radius; lower = on-screen scale bar length, fallback cell diameter, blank min-distance. Bottom right, a box with a 3 px #C0392B left rule: "A bar labelled 50 µm is drawn 137.7 px; at 0.7566 µm/px those pixels span 104.2 µm." Bottom strip, 3 px #C0392B rule: "Two pixel sizes, 2.08× apart, feed different consumers — and no code path compares them."

---

> **REVISION: MERGE→F103** — Status board, dependency gating, paused register and the one paused subsystem are four views of one table. Rebuild as a matrix so it stops being bullets in a box.

### F113 — Shape clustering is paused because the circularity guardrail is not wired yet

**Section:** Open Questions · **Priority:** deep · **Type:** dependency graphic: built view-only components vs unbuilt inference path, with the hard link from 'grouping variable' to 'confound panel + provenance assertion'

**Why this figure exists**
The Results → Shape Clusters tab is live on `main` and looks finished — prototype glyphs, embedding scatter, k-sweep, cluster table, montage — so anyone who has seen a screenshot assumes it is already producing statistics. It is not: it is a viewer, stopped at a phase boundary on purpose. The figure answers the question the audience will actually have ("why is a finished tab not being used?") with a specific inference hazard rather than a generic "future work" bullet, and it states the exact resume condition: the confound panel and the `feature_provenance()` run-path assertion must land in the same shipment as the grouping-variable wiring. Without this slide, a committee member sees an unused feature and reads it as unfinished engineering, when it is actually a deliberate refusal to ship an inference path without its guard.

**The one takeaway**
*The shape tab is view-only on purpose — the confound panel and the provenance assertion are not follow-ups to the grouping-variable wiring, they are part of it.*

**What it must show**

BUILT side (all verified in repo):
- `raman/imaging/shape_descriptors.py` — outline → dimensionless shape feature vector (elliptic Fourier invariants + 5 interpretable scalars), two build-gates (repeatability, ±1 px ICC). Source: `docs/superpowers/specs/2026-07-19-shape-clustering-STATUS.md:17-18`.
- `raman/analysis/shape_clustering.py` — scaling → PCA → **structure gate** → k selection → bootstrap stability → descriptive naming; structure gate is a conjunction (gap test **and** pairwise separation) because the gap test alone passes a continuum. `STATUS.md:19-22`; constants verified in `src/raman/analysis/shape_clustering.py:39-50`: `MIN_N_TO_CLUSTER = 50` (n cells), `MIN_N_TO_PROMOTE = 150` (n cells), `JACCARD_STABLE = 0.75` (unitless, 0–1), `STRUCTURE_ALPHA = 0.05` (unitless), `K_RANGE = (2, 8)`.
- `raman/analysis/shape_clusters_panel.py` — the Qt tab. **View only.** `promote_allowed` is initialised `False` on every return path (`shape_clustering.py:553`), and the `Use as Group Variable` button is constructed then immediately `setEnabled(False)` (`shape_clusters_panel.py:334-335`).
- Test counts, verified by `grep -c "def test_"`: `test_shape_descriptors.py` 41, `test_shape_clustering.py` 40, `test_shape_clusters_panel.py` 30, `test_shape_confounds.py` 19 = **130 test functions** (the status note's "~150 tests" counts parametrised cases; 10 `@parametrize` decorators present). Use 130 on the slide, or the phrase "~150 collected".

NOT-BUILT side (Phase 4):
- Grouping-variable wiring into Group Stats / Ask — **SPECIFIED, NOT BUILT** (`STATUS.md:36`, "large — the real payoff").
- Confound panel — **PARTLY BUILT**, and this nuance is worth showing: the pure math already exists as `raman/analysis/shape_confounds.py` (354 lines, 19 tests: `continuous_across_groups`, `covariate_contingency`, `size_leakage_report`, `CRAMERS_V_FLAG = 0.3`), but a repo-wide grep shows **zero importers outside its own test file** — no UI consumes it (`STATUS.md:21-22`, verified).
- `feature_provenance()` run-path assertion — **SPECIFIED, NOT BUILT.** The function returns `{"source": "brightfield_outline", "features": [...]}` and its own docstring says: *"That check is NOT yet enforced anywhere."* (`shape_clustering.py:23-25, 65-77`). Verified: it is called once inside its own module (`:553`, embedded in the result dict) and imported by nothing else in `src/`.

**Two corrections to the supplied material — the figure must use the corrected version:**
1. The brief's phrasing "clustering on brightfield geometry and then testing those same cells' spectra would be circular" is **not** what the repo says. Design spec §6.3 (`docs/superpowers/specs/2026-07-19-shape-clustering-design.md:575-600`) titles that case *"Valid inference, confounded interpretation"* — the label-shuffle test has valid type-I error, but shared nuisances (thickness/volume, focus z, well position, confluency) make it true-but-uninteresting. The genuinely **forbidden, hard-blocked** case is clustering on a *Raman-derived* feature and then testing those spectra. So the two Phase-4 guardrails answer two different hazards, and the figure should say so: the confound panel guards *confounded interpretation*; the provenance assertion guards *circularity*.
2. Notebook line numbers have shifted: the prototype-glyph legend description is at `RESEARCH_NOTEBOOK.md:542-548`, not 401-407.

**Layout**
Two panels, 5 + 7 columns, read left → right. No locator inset (Open-Questions figures carry none; that corner stays empty).

- **TITLE band** (y 0.45–1.20): title at left margin; `OPEN QUESTIONS` right-aligned in ANNOTATION caps `INK-2`; `F113` in ANNOTATION mono above it.
- **Panel A — "Built and on `main` (phases 0–2)"** — x 0.55–5.51 in, y 1.55–6.35. `PANEL` fill, 1 px `RULE` border. Three architecture layer-blocks stacked vertically, each 4.60 × 0.86 in with 0.26 in gaps, connected top→bottom by 2 px `INK-2` dataflow arrows carrying `outlines` then `labels + profile`. Each block: module basename in LABEL mono, one-line role in ANNOTATION beneath, 4 px left accent bar, 4 px BUILD-STATUS stripe along its bottom edge with the status word in ANNOTATION caps bottom-right. Blocks 1–2 accent `SOFTWARE` (pure, Qt-free); block 3 accent `UI-LAYER`. All three stripes solid `SOFTWARE` = `BUILT`. Beneath the stack, at y ≈ 5.75: one ALL-CAPS status chip `VIEW ONLY · PAUSED AFTER PHASE 2` (LABEL, +40/1000 letterspacing, `NEUTRAL-3` dotted 4 px stripe under it = PAUSED), and under it the disabled-button quote in ANNOTATION.
- **Panel B — "Phase 4: the inference path (not built)"** — x 5.81–12.78 in, y 1.55–6.35. Three blocks stacked, same geometry (6.60 × 0.86 in). A single 3 px `FIX` bracket runs down the left inside edge spanning all three blocks, labelled at its top `ONE SHIPMENT — NEVER SEQUENTIAL`. Block stripes top→bottom: vertical-hatch `NEUTRAL-3` `SPECIFIED, NOT BUILT` · `NEUTRAL-2` 50 % `PARTLY BUILT` · vertical-hatch `NEUTRAL-3` `SPECIFIED, NOT BUILT`.
- **The bypass** — one 2 px `PROBLEM` dashed arrow (`4,3` dash) leaving the right edge of block B1, arcing outside the teal bracket and past B2/B3, ending at a small `PANEL`-filled, 1 px `RULE` node at x ≈ 12.4 in labelled `Raman spectral test`. A `✕` sits at the arrow's midpoint with the reason in ANNOTATION `PROBLEM` beside it. An `OPEN` badge (problem-badge geometry, `PANEL` fill, 1.5 px `PROBLEM` outline, `!`) sits at Panel B's top-left.
- **One ANNOTATION line** across the full width at y 6.45, `INK-2`: the phase-3/5 aside.
- **TAKEAWAY strip** from y 6.65: 3 px left rule in `FIX` `#0F766E`, then the takeaway sentence in HEAD 600 `INK`.

Approximate canvas share: Panel A 36 %, Panel B 50 %, title + takeaway 14 %.

**Color & style application**
- `SOFTWARE` `#46618C` — pure/Qt-free modules (accent bars on `shape_descriptors.py`, `shape_clustering.py`) **and** the solid BUILT stripe. `UI-LAYER` `#EDD9CE` fill + `HUMAN` `#A8623C` 1.5 px stroke — the Qt tab block only.
- `NEUTRAL-3` `#98A1AC` vertical hatch = SPECIFIED, NOT BUILT; `NEUTRAL-2` `#BFC6CF` at 50 % = PARTLY BUILT (the confound math); `NEUTRAL-3` dotted = PAUSED (the feature status chip). Hatch angle is fixed by the system: vertical = planned/not-built.
- `FIX` `#0F766E` — the bracket and the `GUARD` wording; it encodes "the thing that closes the failure", used here as a 3 px rule, never as an area fill (no collision with `NUCLEUS`, which does not appear).
- `PROBLEM` `#C0392B` — the dashed bypass arrow, its `✕`, its reason text, and the `OPEN` badge outline. Crimson appears only as a struck-out path and a badge; no green data mark exists in this figure, so the deuteranopia pairing rule is satisfied by construction.
- `INK` `#1F2937` type, `INK-2` `#5B6572` roles/annotations, `RULE` `#C7CDD6` borders, `PANEL` `#F5F7FA` panel fill. Module names, `feature_provenance()`, the returned dict, and the button label are JetBrains Mono at the surrounding step.
- Motifs reused: architecture layer-block with BUILD-STATUS stripe (§6.11), dataflow arrow with payload label (§6.7), struck-out forbidden path (§6.7), OPEN problem badge (§6.9). No cell, nucleus, laser-spot or spectrum glyph — this figure is entirely system register.

**Annotations & callouts**
- Title: `Shape clustering is paused because the circularity guardrail is not wired yet`
- Panel A head: `A · Built and on main — phases 0–2`
  - `shape_descriptors.py` / `Outline → dimensionless shape features (EFD invariants + 5 scalars)` / `BUILT`
  - `shape_clustering.py` / `Scale → PCA → structure gate → k → bootstrap stability → names` / `BUILT`
  - `shape_clusters_panel.py` / `Results → Shape Clusters tab: prototype glyphs, scatter, k-sweep` / `BUILT`
  - Arrow payloads: `outlines`, `labels + profile`
  - Chip: `VIEW ONLY · PAUSED AFTER PHASE 2`
  - Under chip: `Button "Use as Group Variable" is built disabled: "not wired up yet — that lands with the Ask and Group Stats integration."`
  - Corner note: `130 test functions across 4 co-located test files · fast suite + boot check green`
- Panel B head: `B · Phase 4 — the inference path (not built)` + `OPEN` badge
  - `Grouping-variable wiring` / `Shape class usable in Group Stats / Ask` / `SPECIFIED, NOT BUILT`
  - `Confound panel` / `shape_confounds.py exists (19 tests); no UI imports it. Cramér's V > 0.3 (unitless) ⇒ "not a morphology finding"` / `PARTLY BUILT`
  - `feature_provenance() assertion` / `{"source": "brightfield_outline"} is recorded — "That check is NOT yet enforced anywhere."` / `SPECIFIED, NOT BUILT`
  - Bracket label: `ONE SHIPMENT — NEVER SEQUENTIAL`
  - Bypass arrow reason: `Wiring the grouping variable alone = a confident finding nobody can defend`
  - Bypass endpoint node: `Raman spectral test`
  - Hazard sub-labels (ANNOTATION, `INK-2`): beside B2 — `Is the class really size, focal band, hand-editing, or cell line? (spec §6.2)`; beside B3 — `Hard block: cluster on a Raman-derived feature, then test those spectra (spec §6.3)`
- Full-width aside: `Phase 3 (persistence) and Phase 5 (Explore colour-by) are small and not the blocker.`
- Takeaway: `The confound panel and the provenance assertion are not follow-ups to the grouping-variable wiring — they are part of it.`

**Deliberately omitted**
- The k-sweep plot, embedding scatter and member montage — the tab's contents are not the point, its status is.
- The EFD phase-invariant derivation and the auto-naming thresholds — parameters the takeaway does not depend on.
- The six adversarial-review rounds — a real lesson, but a second takeaway, so a second figure.
- The gap-vs-separation conjunction detail — one clause on the block is enough.
- The verbatim pause quote ("right now it's just nice to be able to eyeball the shapes") — speaker notes; it dilutes a slide that is about the guardrail, not the motive.

**Data / assets needed**
None — fully schematic; every string above is quoted from `docs/superpowers/specs/2026-07-19-shape-clustering-STATUS.md`, `docs/superpowers/specs/2026-07-19-shape-clustering-design.md` §6.2–6.3, `src/raman/analysis/shape_clustering.py`, `src/raman/analysis/shape_clusters_panel.py`, `src/raman/analysis/shape_confounds.py`. Optional enhancement: a 0.6 in crop of the tab's prototype-glyph row (Results → Shape Clusters) placed inside Panel A block 3 — the app could not be launched under this task's constraints, so that crop is **[PLACEHOLDER — presenter to supply]**.

**Prompt for a graphics AI**
Draw a flat 13.333 × 7.5 in light-background (`#FFFFFF`) slide, Inter type, no shadows or 3D. Title top-left, 28 pt: "Shape clustering is paused because the circularity guardrail is not wired yet"; right-aligned "OPEN QUESTIONS" and "F113" in 13 pt `#5B6572`. Two bordered panels (`#F5F7FA` fill, 1 px `#C7CDD6`): left 5 columns headed "A · Built and on main — phases 0–2", right 7 columns headed "B · Phase 4 — the inference path (not built)". Panel A: three stacked rectangles labelled in mono "shape_descriptors.py", "shape_clustering.py", "shape_clusters_panel.py", each with a 4 px left accent (`#46618C`, `#46618C`, `#A8623C`), a one-line 13 pt grey role beneath, and a solid `#46618C` bottom stripe reading "BUILT"; thin grey arrows between them labelled "outlines" and "labels + profile"; below, a caps chip "VIEW ONLY · PAUSED AFTER PHASE 2". Panel B: three stacked rectangles — "Grouping-variable wiring", "Confound panel", "feature_provenance() assertion" — with vertical-hatched `#98A1AC` stripes reading "SPECIFIED, NOT BUILT" (middle one 50 % `#BFC6CF`, "PARTLY BUILT"), joined by a 3 px teal `#0F766E` bracket labelled "ONE SHIPMENT — NEVER SEQUENTIAL". One dashed 2 px crimson `#C0392B` arrow with a midpoint ✕ leaves the top block, arcs around the bracket, and ends at a small node "Raman spectral test". Bottom strip: 3 px `#0F766E` rule plus 20 pt sentence "The confound panel and the provenance assertion are not follow-ups to the grouping-variable wiring — they are part of it."

---
