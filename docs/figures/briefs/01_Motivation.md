# Motivation — 10 figures

| ID | Status | Priority | Title |
|---|---|---|---|
| F01 | KEEP | core | The claim and its fence: many stains from one label-free spectrum |
| F02 | KEEP | core | One stain per coverslip: the physical multiplexing wall |
| F03 | KEEP | core | What one single-cell Raman spectrum actually is |
| F04 | KEEP | core | Raman never sees the stain — the guarantee and the weak link |
| F05 | KEEP | supporting | Eleven hours buys one field: why acquisition is targeted, not raster |
| F06 | KEEP | core | The platform: one spectrum, a registry of stain models, a qualified multiplex |
| F07 | KEEP | supporting | Where this sits: label-free-to-readout prior art and the empty square |
| F08 | MERGE→G02 | core | Claim versus evidence: real, modest, and not yet a generalization claim |
| G02 | KEEP | core | One stain measured: the evidence behind the many-stain claim |
| G12 | KEEP | core | A virtual stain must arrive with an interval and the right to refuse |

---

### F01 — The claim and its fence: many stains from one label-free spectrum

**Section:** Motivation · **Priority:** core · **Type:** hero claim sentence with a boxed scope-fence strip of 5 boundary chips, plus a small struck-through IS-NOT column

**Why this figure exists**

Every version of this talk currently opens by describing a desktop application, which leaves the audience holding a tool demo instead of a testable assertion. This slide replaces that opening with one sentence the presenter can defend, and pins the four boundaries the audience will otherwise probe for at random: one excitation wavelength, two cell lines, one batch, nothing deployed. It also settles the single most-repeated misreading of the project — that this is a viability paper — inside the same object, by showing that the architecture pays for a per-stain registry and a fan-out panel precisely because live/dead is one instance rather than the subject. Merging the hero claim with the IS/IS-NOT panel avoids two near-identical slides and makes the fence read as part of the claim rather than as a later apology.

**The one takeaway**

*Live/dead is the first instance of a many-stain machine — today the claim stops at one batch and 532 nm.*

**What it must show**

- **The claim sentence**, paraphrased from the verbatim platform goal: "predict *many* fluorescent stains from a single cell's Raman spectra, so that measuring Raman on unstained cells yields a **virtual multiplex** readout (live/dead, proliferation, SA-β-gal, marker antibodies) without physically running every stain. Live/dead is one example, not a hardcoded type." — `docs/superpowers/specs/2026-07-15-ml-tab-design.md` §1, line 22. VERIFIED.
- **The IS side, as a fan-out micro-diagram**: one unstained cell → one spectrum → N per-stain models → N predicted per-cell columns. Source: "Each registered stain model is an independent predictor… The panel fans **one spectrum out to all registered models** → a per-cell **virtual multiplex** vector" — same file, §11, line 187. VERIFIED. The registry is "the saved best model per stain, versioned, reloadable, provenance-stamped" (§2, line 44 table). VERIFIED.
- **Named target stains beyond viability**, to be drawn as sibling model chips: `live/dead`, `SA-β-gal`, `EdU`, `p16/p21/γH2AX` — `docs/superpowers/specs/2026-07-19-ml-plan-revision-and-chemical-priors.md` lines 147–148. VERIFIED (file uses U+2011 non-breaking hyphens; grep with `Raman.visible`).
- **Boundary chip 1 — excitation and spectral window.** `laser_nm: 532` (`configs/config.yaml:23`); "Confirmed params: 532 nm, 5 acc × 1 s" (`STATUS.md:77`); 1024 native detector channels cropped by `crop_range: [370.0, 3100.0]` (`configs/config.yaml:60`) to ~668 tested wavenumbers (`docs/superpowers/specs/2026-07-19-…-chemical-priors.md:308,332`; `spectra: (N_cells, 668) float32` in `docs/superpowers/specs/2026-05-26-single-cell-raman-explorer-design.md:168`). ALL VERIFIED.
- **Boundary chip 2 — cell types.** "roughly-round Huh7 **and** long/spindly primary human dermal fibroblasts (pHDFs), so a single fixed convention is wrong" — `docs/research/2026-07-09-spatial-encoding-and-ml-architecture.md` §1. Restated in code: "roughly-round cells (e.g. Huh7) and long/spindly ones (e.g. pHDFs)" — `src/raman/imaging/cell_geometry.py:15`. VERIFIED.
- **Boundary chip 3 — one batch, one slide.** "All ~2045 cells are one slide" — `docs/planning/EXTERNAL_REVIEW_2026-07-13.md:142` (finding S4). "~2,000 cells / one batch" — ml-tab-design §8, line 124. Point list in use: "2030 rows… ~9 mm field" — `STATUS.md:78`. ALL VERIFIED. *Presenter caution: 2,030 is the planned point-list row count, ~2,045 is the cell count in the review finding; do not merge them into one number on the chip.*
- **Boundary chip 4 — evidence today.** "Raman→live/dead is *real but modest* (continuous ρ≈0.42, binary AUC≈0.69), single-batch, random k-fold (not grouped)" — ml-tab-design §1, line 24. VERIFIED. Units: ρ (Spearman, unitless, −1 to 1); AUC (unitless, 0–1).
- **Boundary chip 5 — nothing shipped.** "there is **no supervised ML in the shipped app**" (ml-tab-design §1, line 24), **as amended** by delta D1: "*no stain-prediction ML; the only supervised estimator is a spatial-kriging GP for OSP field reconstruction*" (`analysis/field_reconstruction.py:270,296`) — `docs/superpowers/specs/2026-07-19-…-chemical-priors.md:40–47`. VERIFIED. The chip must use the amended wording, not the superseded absolute one.
- **IS-NOT line 1 — not a viability paper.** "Live/dead is one example, not a hardcoded type." ml-tab-design §1. VERIFIED.
- **IS-NOT line 2 — not a deployed predictor.** "What this tab is (v1): an **evaluation/answer-the-question harness**… You earn trust before deploying predictions, and on one batch you cannot yet certify generalization." ml-tab-design §1, line 26. VERIFIED. The registry itself does not exist yet, so the count of registered stain models today is **0** (derived from D1: no `analysis/ml/` package, no `MLDataset`).
- **IS-NOT line 3 — not stain-chemistry detection.** "The prediction targets (live/dead, SA-β-gal, EdU, p16/p21/γH2AX) are **not themselves Raman-visible**; the chemical prior helps represent the *bulk biochemistry*… that correlates with those cell states, not the stain molecule." — chem-priors doc lines 147–148. VERIFIED.
- **No unverifiable quantity appears on this figure.** Nothing here needs a `[PLACEHOLDER — presenter to supply]`.

**Layout**

Canvas 13.333 × 7.5 in. Margins L/R 0.55 in, top 0.45 in, bottom 0.40 in; live width 12.23 in, 12 columns of 0.82 in with 0.22 in gutters. Four horizontal bands, read strictly top → bottom, then left → right within the middle band.

1. **Title band, y 0.45–1.20 in.** Title `The claim and its fence: many stains from one label-free spectrum` at TITLE (28 pt / 600), left-aligned on the left margin, one line. `F01` in ANNOTATION mono `INK-2` at the right margin above; section tag `MOTIVATION` in ANNOTATION caps `INK-2` right-aligned on the title baseline.

2. **CLAIM band, y 1.30–2.62 in, full 12.23 in width, no panel fill, no border.** The claim sentence set at TITLE step (28 pt / 600), two lines, leading 1.35×, left-aligned on the left margin. The phrase `one Raman spectrum` is the only coloured run. ~18 % of canvas height.

3. **BODY row, y 2.88–4.62 in (1.74 in tall), split 8 + 4 columns.**
   - **Left panel A, x 0.55–8.69 in (8 cols).** No fill, no border. Panel heading `What this is` at HEAD (20 pt / 600) on the top line. Beneath it, a left-to-right fan-out chain occupying the remaining ~1.35 in:
     (a) at x ≈ 0.60, one **cell glyph** 0.42 in wide, near-circular (Huh7, aspect 1.1), with three **laser-spot glyphs** inside it; caption beneath in ANNOTATION `INK-2`: `unstained cell`.
     (b) a **dataflow arrow** (2 px, open 30° V-head) right to x ≈ 2.05, carrying the payload string `spectra (N, 668)` in ANNOTATION mono riding the arrow.
     (c) a **spectrum sparkline** 1.10 in wide, aspect 4:1, no axis box, no fill; single ANNOTATION line beneath: `Raman shift (cm⁻¹): 370 → 3100`.
     (d) from the sparkline's right edge, three dataflow arrows **fan** (one up ~0.42 in, one level, one down ~0.42 in) into three stacked **architecture layer-blocks**, each 1.85 × 0.34 in, at x ≈ 4.55: `Live/Dead model` (with `worked example` in ANNOTATION), `SA-β-gal model`, `EdU · p16/p21/γH2AX`. Each block carries a 4 px left accent bar and a 4 px BUILD-STATUS stripe along its bottom edge, plus `SPECIFIED, NOT BUILT` in ANNOTATION caps at its bottom-right.
     (e) one short dataflow arrow from each block into a column of three **fluorescence-tile motifs**, 0.30 in squares, at x ≈ 7.10; a single shared ANNOTATION label to their right reads `predicted per-cell columns`.
   - **Right panel B, x 8.91–12.78 in (4 cols).** `PANEL` fill, 1 px `RULE` border, 0.18 in inner padding. Panel heading `What this is not` at HEAD (20 pt / 600). Three struck-through statements at LABEL (16 pt / 500), each preceded by a 0.13 in `✕`, each followed by one ANNOTATION rebuttal line in `INK-2`. Line spacing 0.42 in between statement groups.

4. **SCOPE-FENCE strip, y 4.88–5.92 in, full 12.23 in width.** A single rectangle with a 1.5 px `INK` border and `PAPER` fill — the visual "fence". Inside, a 0.22 in heading line at LABEL: `The fence around the claim, as of today`. Beneath it, five chips in one row, each 2.21 × 0.72 in with 0.20 in gaps (inner width 11.87 in = 5 × 2.21 + 4 × 0.20). Each chip: `PANEL` fill, 1 px `RULE` border, a 3 px left accent bar, a LABEL-step headline, and one or two ANNOTATION sub-lines (≤ 30 characters per sub-line at 13 pt in 2.21 in).

5. **Reserved empty band, y 5.92–6.55 in.** Left deliberately blank. The bottom-right 2.60 × 0.52 in locator zone must contain nothing — Motivation figures carry no locator inset and the space stays empty.

6. **TAKEAWAY strip, y 6.65–7.10 in, full width.** 3 px left rule, then the takeaway sentence at HEAD (20 pt / 600) in `INK`, one line.

Approximate canvas share: claim 18 %, fan-out 21 %, IS-NOT column 21 %, fence strip 14 %, title + takeaway 16 %, reserved white 10 %.

**Color & style application**

- `PAPER` `#FFFFFF` canvas; `PANEL` `#F5F7FA` for the IS-NOT panel, the five chips and the three model blocks; `RULE` `#C7CDD6` for every 1 px border; `INK` `#1F2937` for the title, the claim sentence, the fence border and the takeaway; `INK-2` `#5B6572` for every caption, sub-line, unit and rebuttal.
- `RAMAN-532` `#17A81A` — the only coloured run in the claim sentence (`one Raman spectrum`), the three laser-spot disks inside the cell glyph, the spectrum sparkline polyline (1.5 px, solid), and the left accent bar of chip 1. Encodes: 532 nm excitation and anything that *is* a Raman spectrum. The sparkline stays **solid** and carries no `SCHEMATIC — NOT MEASURED` tag because it is used here as the §6.4 stand-in motif inside a flow, not as a plotted data series.
- `CELL-EDGE` `#E8B10A` — 2 px closed outline of the cell glyph only, and the left accent bar of chip 2 (the cell-line boundary). Never a fill.
- `BF` fill `#E9EBEE` — the cell glyph interior (unstained, label-free).
- `FL1` `#2E74D9` — the predicted-column tile for Live/Dead (35 % tint fill, 1 px dashed `#2E74D9` border) and the left accent bar of chip 4, because that chip's ρ and AUC are the Live/Dead (Fixable Blue) readout.
- `FL2` `#C24BB8` — the other two predicted-column tiles (35 % tint fill, 1 px dashed border). Dashed borders + the word `predicted` are the redundant encoding for PREDICTED; nothing on this figure is a measured stain value.
- `SOFTWARE` `#46618C` — the 4 px left accent bar on each of the three model layer-blocks.
- BUILD-STATUS stripe on all three model blocks and on chip 5: **vertical-hatched** `NEUTRAL-3` `#98A1AC` = SPECIFIED, NOT BUILT.
- `NEUTRAL-3` `#98A1AC` — left accent bars of chips 3 and 5 (non-semantic).
- `PROBLEM` `#C0392B` — the three IS-NOT statements, their 1.5 px strikethrough rules and their `✕` marks. This is the only crimson on the page and it appears **only** as struck-out text, never as a same-shape sibling of a green mark, satisfying the deuteranopia rule that green and crimson never encode the two arms of one binary contrast.
- Takeaway left rule: `RAMAN-532` `#17A81A`, the figure's dominant semantic colour.
- Motifs reused verbatim: cell glyph (§6.1), laser-spot glyph (§6.3, annotated `not to scale`), spectrum sparkline (§6.4), fluorescence-tile (§6.4), dataflow arrow (§6.7), architecture layer-block with BUILD-STATUS stripe (§6.11).
- Grayscale check: the only same-shape fills are the three predicted tiles (`FL1` L*≈50 vs `FL2` L*≈55) — they are separated by position and by their direct labels, and each tile's parent model block is named in text, so no lightness-only discrimination is required.
- Dark variant: swap base tokens to `#12161B` / `#1B2129` / `#39414B` / `#EDEFF2` / `#A6AEB8`, and hues to `#3FD13F`, `#F5C534`, `#5B9BF5`, `#E07BD8`, `#7C9BC9`, `#E8695B`. Hatches, dashes and layout identical.

**Annotations & callouts**

- Title: `The claim and its fence: many stains from one label-free spectrum`
- Figure ID: `F01` · Section tag: `MOTIVATION`
- Claim (2 lines, 28 pt): `One Raman spectrum from an unstained cell can stand in for many separately-measured fluorescent stain readouts — live/dead is the first worked example, not the subject.`
- Panel A heading: `What this is`
- Fan-out labels, left to right: `unstained cell` · `spectra (N, 668)` · `Raman shift (cm⁻¹): 370 → 3100` · `not to scale` (on the laser spots) · `Live/Dead model` / `worked example` · `SA-β-gal model` · `EdU · p16/p21/γH2AX` · `SPECIFIED, NOT BUILT` (×3) · `predicted per-cell columns`
- Panel B heading: `What this is not`
  - `✕ ~~A viability paper~~` / `Live/dead is one example, not a hardcoded type.`
  - `✕ ~~A deployed predictor~~` / `v1 is an evaluation harness; 0 registered stain models exist.`
  - `✕ ~~Detecting the stain molecule~~` / `Targets are not themselves Raman-visible; Raman reads the bulk biochemistry that correlates with the state.`
- Fence strip heading: `The fence around the claim, as of today`
  - Chip 1: `532 nm only` / `1024 CCD channels → [370, 3100] cm⁻¹` / `→ 668 tested wavenumbers`
  - Chip 2: `Two cell lines` / `Huh7 (round) · pHDF (spindly)`
  - Chip 3: `One batch, one slide` / `≈2,045 cells; 2,030-point list, ~9 mm field`
  - Chip 4: `Evidence: one stain` / `ρ ≈ 0.42 (unitless) · AUC ≈ 0.69 (unitless)` / `random k-fold, not grouped`
  - Chip 5: `Nothing shipped yet` / `No stain-prediction ML in the app` / `only supervised estimator is a kriging GP`
- Takeaway: `Live/dead is the first instance of a many-stain machine — today the claim stops at one batch and 532 nm.`

**Deliberately omitted**

- The locator inset — Motivation figures carry none, and the zone must stay empty.
- Any per-stain performance number other than the one worked example — no second stain has been acquired.
- The prior-art citations (Christiansen, Rivenson, Raman2RNA) — they belong to the positioning figure, not the claim.
- The full preprocessing chain (despike → baseline → Savitzky-Golay → L2) — only the crop and the retained-wavenumber count bear on the fence.
- A legend — every colour on the page is directly labelled at its first and only occurrence.

**Data / assets needed**

None; fully schematic and buildable from this brief alone. Optional upgrade: replace the sparkline with a real mean spectrum exported from a session's `data/processed/<map_id>/per_cell_spectra.npz` (`spectra: (N_cells, 668) float32`, `wavenumbers: (668,) float64`; a real shipped session's measured window is 374–3097 cm⁻¹). If a real curve is used, keep it solid `RAMAN-532` and add the axis end-tick values; sessions are not tracked in git, so the presenter must export it. Speaker-note-only extra (do not draw): the original 2026-05-26 scope listed "Automated cell-type classification, ML labels… downstream supervised analysis is out of scope" as an explicit non-goal (`docs/superpowers/specs/2026-05-26-single-cell-raman-explorer-design.md:24`), which is the "where we started" contrast.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in white (`#FFFFFF`) 16:9 slide in Inter, no shadows, no gradients, no icons. Top-left title at 28 pt `#1F2937`: "The claim and its fence: many stains from one label-free spectrum"; right-aligned 13 pt `#5B6572` tag "MOTIVATION" and "F01". Below, a two-line 28 pt claim: "One Raman spectrum from an unstained cell can stand in for many separately-measured fluorescent stain readouts — live/dead is the first worked example, not the subject." — set the words "One Raman spectrum" in `#17A81A`. Middle band, left two-thirds, heading "What this is": a pale-grey cell blob outlined 2 px `#E8B10A` holding three green `#17A81A` dots, a 2 px `#5B6572` arrow labelled "spectra (N, 668)", a solid green sparkline, then three arrows fanning into three grey `#F5F7FA` boxes with `#46618C` left bars labelled "Live/Dead model", "SA-β-gal model", "EdU · p16/p21/γH2AX", each stamped "SPECIFIED, NOT BUILT", feeding three small dashed-outline tiles (one `#2E74D9`, two `#C24BB8`) labelled "predicted per-cell columns". Right third, a bordered panel "What this is not" with three `#C0392B` struck-through lines: "A viability paper", "A deployed predictor", "Detecting the stain molecule". Beneath both, a thin-bordered full-width strip titled "The fence around the claim, as of today" holding five equal grey chips: "532 nm only", "Two cell lines", "One batch, one slide", "Evidence: one stain", "Nothing shipped yet". Bottom strip, 3 px green rule then 20 pt: "Live/dead is the first instance of a many-stain machine — today the claim stops at one batch and 532 nm." Leave the bottom-right corner empty.

---

### F02 — One stain per coverslip: the physical multiplexing wall

**Section:** Motivation · **Priority:** core · **Type:** annotated 24-well plate schematic with a consequence callout, over a two-lane without/with step chain

**Why this figure exists**

The audience's unspoken objection to virtual staining is "this just saves money — why not run more stains?" This figure answers with Herb's own plate rather than generic literature: every dye in the current panel (senescence stain, Hoechst, MitoView Blue, fixable blue Live/Dead) emits in the same blue channel, so a single fluorescence acquisition cannot resolve two of them, and the prep fixes the cells in 2 % PFA before Raman. The consequence is not a cost, it is a hole in the dataset: the 8 senescence coverslips carry the ML ground-truth label and have **no per-cell viability at all**, so dead cells must be removed by sub-lethal dose plus brightfield morphology plus the purity gate instead of by a stain. Without this slide, the platform reads as a convenience; with it, the second per-cell readout is physically unobtainable, and a label-free predictor is the only route to it.

**The one takeaway**

*Every stain in this panel is blue and the prep is terminal, so 24 coverslips still yield exactly one per-cell readout — a second label on the same cell is unobtainable, not merely expensive.*

**What it must show**

- Plate layout, all verified in `docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md`:
  - Rows = H₂O₂ dose: **A · 0 µM**, **B · 50 µM**, **C · 100 µM**, **D · 200 µM** (line 17).
  - Columns 1–3 harvested **Day 3**; columns 4–6 harvested **Day 5** (line 18).
  - Within each half: col 1/4 **Unstained**, col 2/5 **Senescence**, col 3/6 **Live/Dead** (line 19).
  - **"One coverslip per (dose × stain × day) — 24 total, no replicate within the plate"** (line 28), verbatim.
- The wall, verbatim (line 40): **"All stains are blue → one stain per coverslip."** Materials list (line 49) names them: senescence stain, Hoechst, MitoView Blue, fixable blue Live/Dead — all blue.
- The consequence, verbatim (line 40): the senescence coverslips have **"no per-cell viability"**; dead cells are removed by sub-lethal dose + BF morphology + the single-cell-purity gate, "not by a per-cell viability stain" (§8).
- Terminal prep, from §6 (order matters — live stains first): **Stain (live) → Wash (PBS) → Fix 2 % PFA → Image FL + BF → Raman**. Sample: pHDF passage 4, 50,000 cells/well, 10 × 10 mm glass coverslips (line 3, line 46).
- Only one emission channel: the Live/Dead dye is Thermo **Fixable Blue, ~350 nm ex / ~450 nm em** (`RESEARCH_NOTEBOOK.md:10027`; ml-tab-design.md:160). The **senescence dye's identity and ex/em are `[FILL IN]` in the protocol (line 49) → `[PLACEHOLDER — presenter to supply]`.** Do not print an emission wavelength for it.
- WITH-lane premise, verbatim (`docs/superpowers/specs/2026-07-15-ml-tab-design.md:22`): predict *many* stains from one spectrum "without physically running every stain."
- Acquisition params, verified (`STATUS.md:77`): **532 nm, 5 accumulations × 1 s per spot**. Any time total must be labelled integration-only (`2026-07-04-acquisition-time-estimate-design.md:22`) — this figure prints no time total.
- Build honesty: `src/raman/analysis/ml/` **does not exist**; "there is no supervised ML in the shipped app" (ml-tab-design.md:24). Registered stain models today = **0**.
- Honest-evaluation cost (§10): the entire plate must be repeated on a separate day, replicate-day 2 held out.
- Unverified, must be drawn as `[PLACEHOLDER — presenter to supply]`: max stains co-multiplexable in one FL acquisition; hands-on staining time; reagent cost per stain.

**Layout**

Canvas 13.333 × 7.5 in. Title band top-left: "One stain per coverslip: the physical multiplexing wall"; `F02` in ANNOTATION mono top-right above the right-aligned section tag `MOTIVATION`. Body spans y = 1.30–6.55 in, split horizontally into a top row (3.15 in tall) and a bottom row (1.84 in tall) with a 0.26 in gutter. **No locator inset** — Motivation figures leave that corner empty.

**Panel A — top-left, 7.3 in wide (cols 1–7).** Flat plan view (orthographic, no perspective, no shadow) of one 24-well plate: an outer rounded-rectangle plate body, a clipped top-left A1 corner notch, and a 4 × 6 grid of circular wells, 0.52 in diameter, 0.16 in apart. Row labels at the left, outside the body: `A · 0 µM`, `B · 50 µM`, `C · 100 µM`, `D · 200 µM`, with a vertical bracket labelled `H₂O₂ dose`. Column numbers `1 2 3 | 4 5 6` above, with two spanning brackets `Day 3 harvest` (1–3) and `Day 5 harvest` (4–6), and per-column stain headers `Unstained · Senescence · Live/Dead · Unstained · Senescence · Live/Dead`. Inside each stained well sits the 0.22 in fluorescence-tile motif; unstained wells stay empty with the BLANK dashed outline.

**Panel B — top-right, 4.6 in wide (cols 8–12).** Three stacked blocks, reading top to bottom. (i) **The channel collision:** two small labelled tiles, `Senescence` and `Live/Dead`, side by side, each with a 2 px arrow down into one shared 3.6 × 0.34 in bar labelled `One blue emission channel`; a `✕` sits between the two arrows where they merge. (ii) **Problem badge + consequence:** the badge, then two lines of consequence text. (iii) **Ledger:** a four-row, two-column mini-table of the quantified counts, hairline rules only, plus the two placeholder rows.

**Panel C — bottom, full width 12.23 in.** Two horizontal lanes, each 0.72 in tall, stacked with a 0.14 in gap; lane name at the left margin in LABEL caps. Lane 1 `WITHOUT (today)`: a left-to-right chain of six 1.5 × 0.46 in step boxes joined by dataflow arrows, terminating in a hard stop bar and a struck-out dashed return arrow looping back with a `✕`. Lane 2 `WITH (the platform)`: five boxes, the fourth carrying a spectrum sparkline, the fifth a fan-out of three thin arrows into three stacked 0.9 × 0.13 in predicted-column chips and a BUILD-STATUS stripe. Reading order A → B → C. Takeaway strip from y = 6.65 in, 0.45 in tall, with a 3 px `PROBLEM` left rule.

**Color & style application**

- `BF` fill `#E9EBEE` / stroke `#8C9196` — the plate body and the well rings (the physical substrate).
- `BLANK` (no fill, `#5B6572` 1.5 px dashed) — the 8 **Unstained** wells; emptiness is the encoding.
- `FL2` `#C24BB8` — the 8 **Senescence** wells, drawn as the fluorescence-tile motif (35 % tint fill, 1 px `#C24BB8` **dotted** border).
- `FL1` `#2E74D9` — the 8 **Live/Dead** wells, same tile motif with a 1 px `#2E74D9` **solid** border. FL1/FL2 are separated redundantly by *column position*, *column header text*, and *border line style*, never by hue alone.
- `NEUTRAL-1` `#DDE1E7` fill with `RULE` `#C7CDD6` hairline — the shared "one blue emission channel" bar. It is deliberately neutral: the point is that both readouts collapse into one slot.
- `PROBLEM` `#C0392B` — the `✕` at the channel merge, the problem badge (§6.8), the struck-out forbidden return arrow in lane 1 (§6.7), the hard stop bar, and the takeaway rule.
- `RAMAN-532` `#17A81A` — the Raman step box accent and the spectrum sparkline in lane 2 only.
- `HUMAN` `#A8623C` — 1.5 px left accent bar on wet-lab step boxes (stain, wash, fix). `INSTRUMENT` `#3A3F45` — imaging and Raman boxes. `SOFTWARE` `#46618C` — the stain-model fan-out box, which carries a **vertical-hatched `NEUTRAL-3` build stripe** = SPECIFIED, NOT BUILT, with `SPECIFIED, NOT BUILT` in ANNOTATION caps at its bottom-right.
- `INK` `#1F2937` type and causality arrows; `INK-2` `#5B6572` annotations, units, brackets, placeholders. Panels `PANEL` `#F5F7FA` with 1 px `RULE` border.
- Motifs reused: fluorescence tile (§6.4), spectrum sparkline (§6.4), problem badge (§6.8), struck-out forbidden path (§6.7), dataflow arrow (§6.7), build-status stripe (§6.11).

**Annotations & callouts**

- Panel A heading: `One 24-well plate — dose × stain × day`
- Row bracket: `H₂O₂ dose (µM)`; rows `A · 0` `B · 50` `C · 100` `D · 200`
- Column brackets: `Day 3 harvest (cols 1–3)` · `Day 5 harvest (cols 4–6)`
- Column headers: `Unstained` `Senescence` `Live/Dead` `Unstained` `Senescence` `Live/Dead`
- Under the plate: `One coverslip per (dose × stain × day) — 24 total, no replicate within the plate`
- Panel B (i) label above the merge: `All stains are blue → one stain per coverslip`
- Shared bar label: `One blue emission channel` · beneath it: `Live/Dead = Fixable Blue, ~350 nm ex / ~450 nm em · senescence dye ex/em [PLACEHOLDER — presenter to supply]`
- Panel B (ii) problem badge: `!` `Senescence coverslips have no per-cell viability`
  Sub-line: `Dead cells removed by sub-lethal dose + brightfield morphology + purity gate — not by a stain.`
- Panel B (iii) ledger rows: `Coverslips per plate — 24` · `Per-cell readouts per coverslip — 1` · `Replicates within plate — 0` · `Honest test set — repeat whole plate, separate day` · `Max stains multiplexable in one FL acquisition — [PLACEHOLDER — presenter to supply]` · `Hands-on staining time / reagent cost — [PLACEHOLDER — presenter to supply]`
- Lane 1 name `WITHOUT (today)`; boxes: `Seed pHDF P4` → `Dose H₂O₂` → `Stain (live)` → `Wash (PBS)` → `Fix 2 % PFA` → `Image FL + BF` → `Raman 532 nm`; end bar: `1 readout — cell consumed`
- Lane 1 struck-out return arrow label: `second stain, same cell` · reason in `PROBLEM`: `same blue channel · already fixed`
- Lane 2 name `WITH (the platform)`; boxes: `Seed pHDF P4` → `Dose H₂O₂` → `Image BF` → `Raman 532 nm · 5 acc × 1 s` → `Per-stain model registry`; chips: `Live/Dead (predicted)` `Senescence (predicted)` `+ n more (predicted)`
- Lane 2 build stripe caption: `SPECIFIED, NOT BUILT · 0 registered stain models today`
- Takeaway strip: `Every stain in this panel is blue and the prep is terminal — 24 coverslips still yield one per-cell readout.`
- Footnote, ANNOTATION `INK-2`: `Plate design: 2026-06-29_pHDF_senescence_H2O2_protocol.md §1, §6, §8, §10. pHDF P4, 50,000 cells/well, 10 × 10 mm glass coverslips.`

**Deliberately omitted**

- The H₂O₂ dilution arithmetic and 3× spike table — a protocol detail, not part of the multiplexing claim.
- Any acquisition-time total — the repo's model is integration-only and would read as wall clock.
- The 532 nm vs Fixable Blue spectral-separation axis — that is its own Motivation figure; here only the *shared* blue emission matters.
- The ρ ≈ 0.42 / AUC ≈ 0.69 baseline numbers — this figure argues necessity, not performance.
- The three-actor swimlane band — the two lanes are WITHOUT/WITH, and adding actor lanes would double the row count.

**Data / assets needed**

None — fully schematic and fully derivable from `docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md` (§1 table lines 21–28, §1 note line 40, materials line 49, §6, §8, §10), `docs/superpowers/specs/2026-07-15-ml-tab-design.md:22,24`, and `STATUS.md:77`. The presenter must supply three values before the slide is shown: the senescence dye's identity and ex/em, the maximum number of stains physically multiplexable in one FL acquisition on this microscope, and the hands-on staining time / reagent cost per stain. Until supplied they stay drawn as the literal string `[PLACEHOLDER — presenter to supply]`.

**Prompt for a graphics AI**

Draw a flat vector 13.333 × 7.5 in slide, white `#FFFFFF`, Inter, no shadows, no 3D, no icons. Title top-left, 28 pt: "One stain per coverslip: the physical multiplexing wall"; `F02` and `MOTIVATION` top-right in `#5B6572`. Top-left panel (55 % width): a plan-view 24-well plate, fill `#E9EBEE`, stroke `#8C9196`, clipped top-left notch, 4 rows × 6 circular wells. Rows labelled `A · 0`, `B · 50`, `C · 100`, `D · 200` under a bracket `H₂O₂ dose (µM)`; columns labelled `Unstained`, `Senescence`, `Live/Dead` twice, under brackets `Day 3 harvest` and `Day 5 harvest`. Unstained wells empty with a `#5B6572` dashed outline; senescence wells hold a `#C24BB8` 35 %-tint square, dotted border; live/dead wells a `#2E74D9` 35 %-tint square, solid border. Caption: "One coverslip per (dose × stain × day) — 24 total, no replicate within the plate". Top-right panel: arrows from `Senescence` and `Live/Dead` merging into one grey `#DDE1E7` bar "One blue emission channel", a `#C0392B` ✕ at the merge, and a `#C0392B` badge "Senescence coverslips have no per-cell viability". Bottom: two full-width lanes. `WITHOUT (today)`: Seed → Dose H₂O₂ → Stain (live) → Wash → Fix 2 % PFA → Image FL + BF → Raman 532 nm → `#C0392B` stop bar "1 readout — cell consumed". `WITH (the platform)`: Seed → Dose → Image BF → Raman 532 nm with a green `#17A81A` sparkline → fan-out to three "predicted" chips marked "SPECIFIED, NOT BUILT". Takeaway strip at the bottom, 3 px `#C0392B` left rule.

---

### F03 — What one single-cell Raman spectrum actually is

**Section:** Motivation · **Priority:** core · **Type:** annotated mean spectrum with class-coloured band regions on a wavenumber number-line showing raw span, crop and retained count

**Why this figure exists**

Everyone outside vibrational spectroscopy hears "Raman spectrum" and pictures an anonymous feature vector — a row of floats the model happens to eat. This figure replaces that picture with a chemical inventory: 41 named, DOI-anchored vibrational assignments drawn straight out of a shipped, fingerprinted, schema-validated asset (`src/raman/analysis/chem_priors/band_assignments.json`), so nothing on the slide is drawn from memory. It also settles, on the same axis, the question that reviewers and lab-mates keep asking about the per-wavenumber statistics — *does the test subsample the spectrum?* — with the real budget: 1024 detector channels, one contiguous crop, 668 retained, nothing decimated. Without this figure, the talk spends five minutes defending the axis verbally and still leaves the audience thinking the bands are hand-picked features rather than the full measured window. It also lets the two honest caveats be spoken once, in place, instead of surfacing later as objections.

**The one takeaway**

*A spectrum is 1024 detector channels cropped once to [370, 3100] cm⁻¹ — 668 wavenumbers, none decimated — carrying 41 cited protein / lipid / nucleic-acid / carbohydrate bands whose chemical classes genuinely overlap.*

**What it must show**

All values below are verified against the repo unless flagged.

*The spectrum (top stratum)*
- One real session mean ± std Raman spectrum. x = `Raman shift (cm⁻¹)`, y = `Intensity (L2-normalised, unitless)`. The app's own axis labels are `"Raman Shift (cm⁻¹)"` / `"Mean ± std intensity"` (`src/raman/analysis/band_assignments_panel.py:194–195`); the deck's units rule requires the y-unit be spelled out.
- Arm: **Preprocessed (L2)** — the panel's default (`band_assignments_panel.py:128–129`, `:319`; the alternative is `Raw (co-primary)`).
- Real measured window on the shipped session: **374–3097 cm⁻¹** (`RESEARCH_NOTEBOOK.md`, entry **2026-07-19 — Band Assignments viewer tab**; `Save_Session_21_Date_7_7_26.zip`). All 41 assignments are in-window on it — re-checked against the current asset with `assignments_in_window()`, which returns 0 outside; the cited notebook entry says 40 because it predates the 2026-07-21 curation pass. The exact realised axis is **373.967–3096.804 cm⁻¹**, 668 channels — 374–3097 is that, rounded. Do NOT reuse the area-scan map's window (373.231–3097.402, `data/processed/huh7_singlecell_5_26_26/preprocess_log.yaml`): it is a different acquisition with a different detector axis that also happens to keep 668 channels.

*The band rug (middle stratum) — 41 bands in 4 class lanes*
- Counts by primary biomolecule class, re-derived by running the asset's own classifier `band_assignments.biomolecule_classes()`: **protein 20 · lipid 10 · nucleic acid 8 · carbohydrate 3** = 41.
- Each band is drawn as its `[lo_cm1, hi_cm1]` block. Asset extent: centres span **480 → 3010 cm⁻¹**; block edges span **470 → 3020 cm⁻¹**.
- Confidence tiers: **18 core / 23 extended** (`source_confidence` field). In the app this drives fill opacity (core 0.30, extended 0.15 — `confidence_to_opacity`); here it is encoded by block height (see Layout).
- **CORRECTION to the supplied research material.** `RESEARCH_NOTEBOOK.md` (2026-07-19 entry) says "11 multi-contributor overlap rows". Running the asset's own class parser returns **9** rows that span more than one biomolecule class (850, 940, 1080, 1127, 1240, 1265, 1340, 1450, 2935 cm⁻¹). Ten rows use multi-contributor *phrasing* (`; also` / ` and `), but one of those — 785 cm⁻¹, `"nucleic acid (cytosine, thymine, uracil); also DNA/RNA backbone"` — stays inside one class. **Print 9 on the figure, not 11.**
- Six anchor bands to call out on the spectrum (all verified in the JSON):

  | cm⁻¹ | [lo, hi] | class | mode | tier, n |
  |---|---|---|---|---|
  | 480 | [470, 490] | carbohydrate (glycogen) | skeletal C–C–O / ring deformation | extended, n = 2 |
  | 1004 | [1000, 1006] | protein (phenylalanine) | symmetric aromatic ring breathing | core, n = 3 |
  | 1094 | [1088, 1100] | nucleic acid (DNA/RNA backbone) | PO₂⁻ symmetric stretch (phosphodiester) | core, n = 2 |
  | 1450 | [1440, 1460] | **protein and lipid** | CH₂ / CH₃ deformation | core, n = 4 |
  | 1655 | [1650, 1680] | protein (amide I, α-helix) | amide I (C=O stretch) | core, n = 3 |
  | 2850 | [2840, 2860] | lipid | CH₂ symmetric stretch | core, n = 3 |
- Second overlap exemplar for the callout text: **2935 cm⁻¹**, `"protein; also lipid"`, CH₃ symmetric stretch, core, n = 3.
- Verified gap in the asset: **no curated assignment between 1745 and 2850 cm⁻¹** (next band after the 1745 ester C=O is 2850). One short annotation, no extra object.

*The axis-budget number-line (bottom stratum)*
- Raw detector span: **1024 native samples per spectrum, ≈ −330 to +3806 cm⁻¹**, step **≈4 cm⁻¹ per channel**, non-uniform because the CCD is linear in wavelength, not wavenumber (`RESEARCH_NOTEBOOK.md`, entry **2026-07-18 — Ask tab: equivalence (TOST) test + honest wavenumber-coverage disclosure**). Corroborated against the instrument itself, not just prose: the shipped WITec fixture `data/targeting/fixtures/band_09_result.csv` is 1024 data rows spanning −330.539 to 3806.308 cm⁻¹.
- The one and only spectral-axis reduction: `crop_range: [370.0, 3100.0]` (`configs/config.yaml:60`; same default in `src/raman/imaging/preprocess.py:129`).
- Retained: **668 of 1024** on the operator's real data; **356 dropped** (arithmetic, 1024 − 668). "There is NO decimation, binning, or resampling anywhere, and every per-wavenumber test … iterates ALL columns it is handed" (`RESEARCH_NOTEBOOK.md`, entry **2026-07-18 — Ask tab: equivalence (TOST) test + honest wavenumber-coverage disclosure**).
- Implemented preprocessing order: **crop → despike → baseline → denoise → normalize** (`preprocess.py:118–120`, executed in `transform()` at `:252–311` — crop `:260–261`, despike `:264–271`, baseline `:273–294`, denoise `:296–301`, normalize `:303–309`). The module docstring at `:11` states the *nominal* literature order `despike → crop → …`; lines `:12–17` explain that crop runs first so the Rayleigh/notch wall does not dominate the Whitaker–Hayes modified-z statistic. One annotation line, not a diagram.

*Provenance (footer)*
- Asset carries `schema_version 1` and SHA-256 content fingerprint `7caa50633f61d1bf3b5e4e26dd19c3c5842c7e6feba246051de4612752838903` (short form `7caa5063…`). **Any fingerprint beginning `c668…` — including the 16-hex truncation in the supplied research material — belongs to the superseded pre-2026-07-21 40-row asset. Do not print it; re-read the hash out of the file.**
- The registry is **13 entries, not four reviews**: **3 review compilations** (Movasaghi 2007 `10.1080/05704920701551530`, Talari 2015 `10.1080/05704928.2014.923902`, Czamara 2015 `10.1002/jrs.4607`), **9 primary measurements** (De Gelder 2007 `10.1002/jrs.1734`, Chan 2009, Ilin 2015, Samuel 2022, Nowakowska 2025, Hobro 2007, Chen 2010, Ruokola 2014, Benevides 1997) and **1 primary computation** (Brown 1975). Per-row primary-`source` counts: Movasaghi 23, Czamara 10, Talari 7, Chan 2009 1; the other **nine registry entries are no row's primary source** — they corroborate via `n_sources`, or (Benevides 1997, Brown 1975, both tier-3) are held in the registry only to keep their exclusion auditable and never increment it.

*Both mandatory caveats (verbatim source: the asset's own `provenance_caveats`)*
- Positions transfer to 532 nm, intensities do not.
- Shaded `[lo, hi]` width is cross-study reporting spread of the band **centre** (epistemic), not physical peak width.

**Layout**

One column, three stacked strata sharing a vertical alignment, read strictly top → bottom. No panel letters (it is one continuous graphic, not A/B/C panels). Canvas 13.333 × 7.5 in; margins per §5. The bottom-right locator inset is **omitted** — this is a Motivation figure — and that space stays empty.

- **Title band**, y 0.45–1.20 in: `What one single-cell Raman spectrum actually is` (TITLE, 28 pt / 600, `INK`, left margin). Right margin, same baseline: `MOTIVATION` (ANNOTATION caps, `INK-2`). Above it, top-right: `F03` (ANNOTATION mono, `INK-2`).

- **Stratum 1 — the spectrum**, y 1.30–3.85 in (≈49 % of body height). Plot area x from 1.40 in to 12.78 in (0.85 in reserved left for the y-axis label). x-axis = `Raman shift (cm⁻¹)`, linear, range **374 → 3097**, six labelled ticks at **500, 1000, 1500, 2000, 2500, 3000**, ticks inward only, no gridlines, no top or right spine. y-axis = `Intensity (L2-normalised, unitless)`, autoscaled to the data, **three** ticks only (0, mid, max) — the y-values are not the point. Mean line 2 px; ±std as a filled envelope, no stroke. Six anchor callouts hang from the curve on 1 px `INK-2` leaders, alternating up/down to avoid collision.

- **Stratum 2 — the class rug**, y 3.95–5.05 in (≈21 %). Four horizontal lanes on the *identical* x-scale as stratum 1, each lane 0.22 in tall with a 0.05 in gap, ordered top→bottom by band count: `Protein (20 bands)` · `Lipid (10)` · `Nucleic acid (8)` · `Carbohydrate (3)`. Lane names sit flush left in the 0.85 in gutter at LABEL weight. Each of the 41 assignments is a rectangle spanning `[lo_cm1, hi_cm1]` in its **primary** class lane; **core** bands fill the full 0.22 in lane height, **extended** bands fill the lower 0.11 in. A band that names two classes is drawn **twice**, once in each lane, and the two copies are joined by a 1 px `RULE` vertical tie-line — that tie is what makes "the classes overlap" visible as a shape rather than a sentence. A 1 px `RULE` baseline runs under each lane.

- **Stratum 3 — the axis budget**, y 5.30–6.10 in (≈15 %). A single horizontal number-line on its own, **wider** scale: **−330 → 3806 cm⁻¹**, drawn across the same x-extent (1.40 → 12.78 in), 2 px `INK-2`, with end ticks labelled `−330` and `3806` and a zero tick. The crop window `[370, 3100]` is a filled segment of that line from x ≈ 3.32 in to x ≈ 10.84 in (i.e. 16.9 % to 82.9 % of the raw span). Two 1 px `RULE` leader lines splay upward from the crop segment's two ends to the left and right edges of stratum 1's plot area — an explicit zoom bracket telling the viewer the spectrum above *is* that segment, magnified. Retained/dropped counts label the segment and the two flanks.

- **Caveat block**, y 6.15–6.50 in, two lines, ANNOTATION, `INK-2`, left margin, full width.

- **Takeaway strip**, y 6.65–7.10 in: 3 px left rule in `RAMAN-532` `#17A81A`, then the takeaway sentence at HEAD 20 pt / 600, `INK`.

Total distinct visual objects: spectrum + envelope · six anchor callouts · four-lane rug (41 blocks) · lane labels · overlap callout · number-line with crop bracket · caveat block · provenance footer = **8**.

**Color & style application**

- `RAMAN-532` `#17A81A` (dark `#3FD13F`) — the mean spectrum polyline, 2 px, solid. It is a Raman spectrum; this is its licensed use. The ±std envelope is the same hue at 18 % tint, no stroke — same quantity, its own uncertainty. No other object on the canvas is green.
- `NEUTRAL-4` `#6B7480` → protein lane · `NEUTRAL-3` `#98A1AC` → lipid · `NEUTRAL-2` `#BFC6CF` → nucleic acid · `NEUTRAL-1` `#DDE1E7` → carbohydrate. Biomolecule class is a **non-semantic** category in this deck, so it takes the neutral value ladder, ordered darkest → lightest by band count. Every rug block gets a 1 px `INK-2` `#5B6572` stroke so the lightest lane still reads on `PANEL`.
- **Deliberate deviation, state it in the speaker notes:** the app itself colours these classes with the Okabe-Ito palette (`band_assignments.py:41–48`: protein `rgb(0,114,178)`, lipid `rgb(213,94,0)`, nucleic acid `rgb(0,158,115)`, carbohydrate `rgb(204,121,167)`). Those hues collide with the deck's reserved `FL1` blue, `FL2` magenta and `SIG` purple, so the figure uses the neutral ladder instead. Class separation is carried by **lane position + a spelled-out lane name**, so the <25 L* gaps between adjacent neutrals are permitted under the redundant-encoding rule.
- `INK` `#1F2937` — title, takeaway, axis lines, tick labels' parent axis. `INK-2` `#5B6572` — all annotation, units, callout text, the number-line, the caveats, the provenance footer. `RULE` `#C7CDD6` — lane baselines, the zoom-bracket leaders, the cross-lane overlap ties. `PANEL` `#F5F7FA` — an optional 1 px-bordered fill behind strata 1+2 only; strata 3 and the caveats sit on `PAPER`.
- Motif reused: the **spectrum sparkline** (§6.4) grown to full size — same 1.5–2 px `RAMAN-532` polyline, x = Raman shift increasing left→right, no fill under the curve. This figure is the canonical instance every later sparkline in the deck refers back to.
- No `FL1` / `FL2` / `CELL-EDGE` / `NUCLEUS` / `SIG` / `PROBLEM` / `FIX`, no colormap, no colourbar, no legend key. Type is Inter throughout; JetBrains Mono only for `band_assignments.json`, `crop_range`, `configs/config.yaml:60`, `preprocess.py` and the fingerprint string.

**Annotations & callouts**

Title: `What one single-cell Raman spectrum actually is`
Section tag: `MOTIVATION` · Figure ID: `F03`

Axis titles: `Raman shift (cm⁻¹)` · `Intensity (L2-normalised, unitless)`
Arm chip, top-left inside stratum 1: `Preprocessed (L2) · mean ± std · n = [PLACEHOLDER — presenter to supply] cells`

Anchor callouts (six, in place, ANNOTATION):
`480 cm⁻¹ · glycogen skeletal C–C–O · carbohydrate · extended`
`1004 cm⁻¹ · Phe ring breathing · protein · core`
`1094 cm⁻¹ · PO₂⁻ symmetric stretch · nucleic acid · core`
`1450 cm⁻¹ · CH₂/CH₃ deformation · protein AND lipid · core, n = 4`
`1655 cm⁻¹ · amide I, α-helix · protein · core`
`2850 cm⁻¹ · CH₂ symmetric stretch · lipid · core`

Lane labels: `Protein (20 bands)` · `Lipid (10)` · `Nucleic acid (8)` · `Carbohydrate (3)`
Overlap callout, right of the rug: `9 of 41 bands name more than one class — 1450 and 2935 cm⁻¹ are protein AND lipid. Overlap is preserved, never collapsed to one label.`
Rug gap note, ANNOTATION, centred over 1745–2850: `no curated assignment 1745–2850 cm⁻¹`

Number-line labels:
Left of the crop segment: `dropped`  ·  Right of it: `dropped`
Above the crop segment: `crop_range [370.0, 3100.0] cm⁻¹ — one contiguous crop, configs/config.yaml:60`
Below the crop segment: `668 of 1024 channels retained · 356 dropped · no decimation, binning or resampling`
Under the whole line: `1024 native detector channels ≈ −330 to 3806 cm⁻¹ · ≈4 cm⁻¹ per channel (CCD is linear in wavelength, not wavenumber)`
One line beneath: `Implemented order: crop → despike → baseline → denoise → normalize (preprocess.py). Crop runs first so the Rayleigh wall cannot dominate the despike z-statistic.`

Caveat block (both mandatory):
`Band positions are excitation-independent and transfer to 532 nm. Relative intensities do NOT (ν⁴ + resonance) — do not read peak heights here as 532 nm amplitudes.`
`Shaded width is the cross-study reporting spread of the band centre (epistemic), not the physical peak width; the true FWHM is usually narrower.`

Provenance footer (ANNOTATION, mono for machine strings):
`band_assignments.json · schema_version 1 · SHA-256 7caa5063… · 41 cited rows · 13-source registry (3 review compilations + 9 primary measurements + 1 computation) · Movasaghi 2007 (10.1080/05704920701551530) · Talari 2015 (10.1080/05704928.2014.923902) · Czamara 2015 (10.1002/jrs.4607) · De Gelder 2007 (10.1002/jrs.1734) · Chan 2009 · full registry in the asset's `sources` block`

Takeaway strip:
`A spectrum is 1024 detector channels cropped once to [370, 3100] cm⁻¹ — 668 wavenumbers, none decimated — carrying 41 cited bands whose chemical classes genuinely overlap.`

**Deliberately omitted**

- The full 41-row assignment table — it is the app's Band Assignments tab, not a slide; six anchors carry the point.
- A colour legend for the four classes — lanes are directly labelled in words, so a key would restate them.
- Every preprocessing parameter (despike threshold 7.0 / window 4, arPLS λ = 1e6, SG window 9 ≈ 36 cm⁻¹, polyorder 3) — none of them changes the axis budget, which is the claim.
- The `Raw (co-primary)` arm and the co-primary reporting argument — that is its own Methods figure; showing two curves here would make the takeaway two sentences.
- The wavelength-in-nm axis and any 532 nm Stokes-window arithmetic — derived, not stored in the repo, and it belongs on the spectral-separation figure.
- The `n_sources` corroboration caveat about Movasaghi/Talari shared senior authorship — real, but a speaker-note nuance rather than a mark on the canvas.

**Data / assets needed**

1. **The mean ± std spectrum — must be real, not drawn.** Source: `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip` (≈1.65 GB, deliberately **not** in git). Render it with the existing harness: `python -m raman.app.gui_capture --session data/targeting/sessions/Save_Session_21_Date_7_7_26.zip --out <dir> --scenario band_assignments`, which writes `results_band_assignments.png` plus a widget tree (`src/raman/app/gui_capture.py:1195–1235`). For a vector figure the presenter should instead export the mean and std vectors and the wavenumber axis from the same panel path (`band_assignments_panel.py:308–319`) as CSV. **If a real spectrum is unavailable, the curve must be stamped `SCHEMATIC — NOT MEASURED` in `INK-2` inside the plot area and drawn with a dashed stroke** (§1.8) — do not ship an undeclared invented curve.
2. **The band table — already in the repo, nothing to supply:** `src/raman/analysis/chem_priors/band_assignments.json` (41 rows; centres, `[lo, hi]`, class, mode, source, tier, `n_sources`, fingerprint, DOIs). Class parsing must use `src/raman/analysis/chem_priors/band_assignments.py::biomolecule_classes` so the primary-class assignment matches the app exactly.
3. **The axis budget — already in the repo:** `configs/config.yaml:60` (`crop_range`), `RESEARCH_NOTEBOOK.md`, entry **2026-07-18 — Ask tab: equivalence (TOST) test + honest wavenumber-coverage disclosure** (1024 channels, ≈ −330…3806 cm⁻¹, 668 retained, no decimation).
4. **Cell count for the arm chip — RESOLVED, no longer a placeholder: `n = 2035` cells.** Derived on 2026-07-21 by replaying the app's own ingest path headlessly (`build_recipe.recipe_from_explore_state` → `analysis_ingest.build_art_from_merged` → `band_assignments_panel._spectrum()`); see `tools/figures/` and the RESEARCH_NOTEBOOK entry **2026-07-21 — Figure F03 rendered from real data**. 2051 measured ids − 6 unmatched − 1 user-excluded − 9 lost to point-level cosmic-ray exclusion = 2035. **Note:** the Results snapshot saved *inside* that session says 2044, because the session predates the spike policy (`wh-point-exclusion-v1`); 2035 is the number HEAD produces and is what the figure prints.

**Prompt for a graphics AI**

Draw a flat, 2D, vector scientific slide, 13.333 × 7.5 in, white `#FFFFFF`, Inter type, no shadows, no 3D, no icons. Top-left title in 28 pt semibold `#1F2937`: "What one single-cell Raman spectrum actually is"; top-right small caps `MOTIVATION` and `F03` in `#5B6572`. Three stacked strata share one x-axis, "Raman shift (cm⁻¹)", 374–3097, ticks at 500/1000/1500/2000/2500/3000, no gridlines. Top (49 % height): a single 2 px `#17A81A` mean-spectrum line with an 18 %-tint green ±std envelope; y-axis "Intensity (L2-normalised, unitless)", three ticks; six thin `#5B6572` leader callouts at 480, 1004, 1094, 1450, 1655, 2850 cm⁻¹. Middle (21 %): four labelled horizontal lanes — "Protein (20 bands)" `#6B7480`, "Lipid (10)" `#98A1AC`, "Nucleic acid (8)" `#BFC6CF`, "Carbohydrate (3)" `#DDE1E7` — holding 41 small rectangles, each 1 px `#5B6572` stroked; nine bands appear in two lanes joined by a thin `#C7CDD6` tie. Bottom (15 %): a separate `#5B6572` number-line spanning −330 to 3806 cm⁻¹ with the segment 370–3100 filled and bracketed upward to the plot edges, labelled "668 of 1024 channels retained · 356 dropped · no decimation, binning or resampling". Two grey caveat lines beneath. Bottom takeaway strip with a 3 px `#17A81A` left rule.

---

### F04 — Raman never sees the stain — the guarantee and the weak link

**Section:** Motivation · **Priority:** core · **Type:** wavelength axis showing dye ex/em, the 532 nm line and the Stokes window, feeding a four-link evidence chain with link 3 flagged

**Why this figure exists**

The audience's first real objection to virtual staining is circularity: if the Raman measurement can see the dye, then "Raman predicts the stain" is trivially true and worthless. This figure kills that objection with one physical fact — LIVE/DEAD Fixable Blue is UV-excited (~350 nm ex / ~450 nm em) and the 532 nm laser neither excites it nor collects its emission, so the fluorescence label is an independent ground truth. But the same fact is the honest bad news, and the project's own specs say so in writing: the prediction targets "are **not themselves Raman-visible**", so the model rides on correlated bulk biochemistry, not on the stain molecule. Without this slide the presenter either overclaims (and gets caught) or under-defends (and looks like they never thought about it). It also explains a downstream methodological decision the audience will otherwise find arbitrary — why the permutation test now reports raw and preprocessed spectra as co-primary — and it is drawn from an entry the notebook records as a *corrected mistake*, which makes it an unusually honest teaching slide.

**The one takeaway**

*532 nm neither excites nor collects the stain — which is exactly what makes the label independent, and exactly what makes the prediction indirect.*

**What it must show**

Panel A — the wavelength axis (all values verified):

- Axis: `Wavelength (nm)`, linear, 320 → 660 nm. Labelled ticks at 350 / 450 / 550 / 650 nm.
- `Fixable Blue excitation ≈ 350 nm` — schematic band. Source: Thermo Fisher LIVE/DEAD Fixable Blue, "a UV-excited dye (~350 nm excitation, ~450 nm emission)" — `RESEARCH_NOTEBOOK.md:9652`.
- `Fixable Blue emission ≈ 450 nm` — schematic band. Same source.
- `532 nm laser` — a single vertical line. Excitation is fixed at 532 nm for the whole project: `laser_nm: 532` at `configs/config.yaml:23`.
- `Raman Stokes collection window 542.7 – 637.1 nm` — a shaded band. **DERIVED, not a stored repo value.** Arithmetic: 10⁷/532 nm = 18797.0 cm⁻¹; 18797.0 − 370 → 542.7 nm, 18797.0 − 3100 → 637.1 nm, using `crop_range: [370.0, 3100.0]` cm⁻¹ at `configs/config.yaml:60`. Must be labelled `derived from 532 nm + crop [370, 3100] cm⁻¹`.
- Separation callout: `≈ 93 nm of empty spectrum between emission and collection (derived)`.
- The corrected premise, struck out: the earlier claim that "the dye fluoresces at 532 nm" was explicitly wrong and corrected in place on 2026-07-05 — `RESEARCH_NOTEBOOK.md:9646–9655`, entry "Correction: the Live/Dead stain does NOT confound the 532 nm Raman".
- Both dye bands are illustrative shapes, so the panel carries `SCHEMATIC — NOT MEASURED` (system §1.8). Only the four wavelength *positions* are claims.

Panel B — the four-link evidence chain:

1. **A cell has chemistry** — "protein/lipid/nucleic-acid/glycogen shifts"; reference basis components "protein, lipid/lipid-droplet, DNA, RNA, glycogen" — `docs/superpowers/specs/2026-07-19-ml-plan-revision-and-chemical-priors.md` §6.5.0 (line 147), §6.5.5.
2. **532 nm Raman reads that chemistry** — "Because Raman scattering is (to first order) linear in concentration, the linear mixing model … is physically justified" — same file, line 169.
3. **FLAGGED — the stain reports a state the Raman cannot see** — verbatim: "The prediction targets (live/dead, SA-β-gal, EdU, p16/p21/γH2AX) are **not themselves Raman-visible**; the chemical prior helps represent the *bulk biochemistry* … that correlates with those cell states, not the stain molecule." — same file, lines 147–149; restated as paper caveat #1 at line 299.
4. **So Raman predicts the stain — really, but modestly** — "Raman→live/dead is *real but modest* (continuous ρ≈0.42, binary AUC≈0.69), single-batch, random k-fold (not grouped)" — `docs/superpowers/specs/2026-07-15-ml-tab-design.md:24`.

Link-3 callout — the two named noise sources:

- **Label noise:** every Raman point inside a cell inherits one whole-cell-mean FL value; "that global mean is **label noise** … Because FL is the prediction target, that noise caps the achievable Raman→stain correlation" — `docs/superpowers/specs/2026-07-14-per-point-fl-colocalization-design.md:20–30` (mechanism: `regionprops(...).intensity_mean`, `src/raman/imaging/cells.py:240`).
- **Size-as-confound:** "Also watch **size-as-confound** (the live/dead baseline already exploits dead-cell size)" — `2026-07-15-ml-tab-design.md:148`.

Two consequences of the one fact (drawn as a fork, not as text):

- Guarantee → the label is an independent ground truth; correlating Raman-defined groups against it "is a legitimate cross-check, not circular" — `RESEARCH_NOTEBOOK.md:9658–9662`.
- Downstream decision → with the confound void, raw and preprocessed spectra are now reported **co-primary** — `RESEARCH_NOTEBOOK.md:9595` ("Group Stats: report RAW and PREPROCESSED as co-primary"); implemented at `src/raman/analysis/coprimary.py`.

One-line footnote (verified, and its build status stated): the spec requires this be *demonstrated*, not assumed — a two-test permutation + TOST-equivalence gate whose "Expected outcome for Fixable Blue … certified clean, empty mask — *demonstrated*, not assumed" (`2026-07-15-ml-tab-design.md` §10.1(1)). That gate is **SPECIFIED, NOT BUILT** (no supervised-ML module in `src/raman/analysis/`; verified — there is no `ml/` package).

**Layout**

Two stacked full-width panels, read top → bottom.

TITLE band, y 0 – 0.75 in: `Raman never sees the stain — the guarantee and the weak link` at TITLE step, left margin 0.55 in. Right margin, same baseline: `MOTIVATION` in ANNOTATION caps, `INK-2`. Above it, `F04` in ANNOTATION mono, `INK-2`.

**Panel A — the wavelength axis.** Full live width (x 0.55 → 12.78 in), y 1.30 → 3.75 in, ≈ 47 % of body height. `PANEL` fill, 1 px `RULE` border. Inside it a single horizontal axis, baseline at y = 3.20 in, running x = 1.15 → 12.20 in, mapping 320 → 660 nm linearly (nm → x: `x = 1.15 + (nm − 320)/340 × 11.05`). Bands rise upward from the baseline, max height 1.30 in.

- Dye excitation band centred at x = 2.13 in (350 nm), width ≈ 0.75 in, dashed outline.
- Dye emission band centred at x = 5.38 in (450 nm), width ≈ 0.90 in, dashed outline.
- Laser line: vertical 2.5 px stroke at x = 8.04 in (532 nm), full panel height, label above the axis.
- Stokes window: shaded rectangle from x = 8.39 in (542.7 nm) to x = 11.46 in (637.1 nm), height 0.85 in, solid top edge.
- Dimension line with arrow ends between x = 5.83 in (edge of the emission band) and x = 8.39 in, sitting 0.18 in below the baseline, labelled `≈ 93 nm (derived)`.
- Struck-out premise: a 2 px dashed crimson connector from the emission band to the laser line at y = 2.10 in with a `✕` at its midpoint, its label struck through; a small `FIX` chip sits immediately to its right.
- `SCHEMATIC — NOT MEASURED` in ANNOTATION, `INK-2`, top-left inside the panel padding.

**Fork.** From the bottom centre of Panel A, a short vertical `INK` causality stem at x ≈ 6.6 in, y 3.75 → 3.88 in, splitting into two 2 px `INK` causality arrows (filled triangular heads) that land at Panel B: the left one at the head of the chain, the right one on link 3's badge. Each carries a short verb phrase (§6.7).

**Panel B — the four-link chain.** Full live width, y 4.01 → 6.55 in, ≈ 49 % of body height. Four equal boxes, each 2.55 in wide × 0.95 in tall, top edge at y = 4.30 in, left edges at x = 0.70 / 3.62 / 6.54 / 9.46 in, separated by 0.37 in gutters that hold the three connectors. Connectors: identical 2 px `INK` causality arrows, filled triangular heads — the chain's weakness is carried by box 3's treatment, never by an ambiguous arrow style. Beneath box 3, a callout box 5.60 in wide × 0.95 in tall (x 5.20 → 10.80 in, y 5.45 → 6.40 in) holding the two named noise sources as two lines, connected up to box 3 by a 1 px `RULE` leader.

**TAKEAWAY strip**, y 6.65 → 7.10 in: 3 px left rule in `RAMAN-532`, then the takeaway sentence in HEAD weight 600, `INK`.

**No locator inset** — Motivation figures omit it and the bottom-right space stays empty (system §5).

**Color & style application**

- `FL1` `#2E74D9` — the two Fixable Blue bands, at 35 % tint fill with a 1.5 px dashed `FL1` outline, and their in-place labels. This is the honest emission colour and its only permitted meaning.
- `RAMAN-532` `#17A81A` — the 532 nm laser line (solid 2.5 px), the Stokes collection band (20 % tint fill, solid 1.5 px top edge), the takeaway strip's 3 px left rule, and the accent on link 2. Reserved: nothing else on this figure may be green.
- `PROBLEM` `#C0392B` — used only as (a) the struck-out wrong-premise connector with its `✕`, and (b) the 1.5 px outline of box 3 plus its `OPEN` badge and its heading text. Confined to a struck-out path and badges exactly as §3 requires, so it never sits beside green as a same-shape sibling.
- `FIX` `#0F766E` — one filled chip, `✓ CORRECTED 2026-07-05`, and nothing else.
- `INK` `#1F2937` — causality arrows (fork + chain connectors), box text, axis line. `INK-2` `#5B6572` — ticks, units, the `derived` qualifiers, `SCHEMATIC — NOT MEASURED`, the footnote, dimension line.
- `PANEL` `#F5F7FA` fill + 1 px `RULE` `#C7CDD6` border — both panels, all four chain boxes, the callout box. Boxes 1, 2 and 4 are plain; box 3 swaps its border for the 1.5 px `PROBLEM` outline.
- Motifs reused: **causality arrow** (§6.7, solid `INK`, filled triangular head) for the fork and the chain; **struck-out / forbidden path** (§6.7, dashed `PROBLEM` + `✕` + reason) for the wrong premise; **problem badge, OPEN variant** (§6.9, `PANEL` fill with 1.5 px `PROBLEM` outline and `!`) on link 3 — it is an acknowledged open weakness, not a fixed defect; **fix badge** (§6.9) for the correction.
- Redundant encoding: link 3 is distinguished three ways — crimson outline, `OPEN` badge, and the word `WEAK LINK` in its heading — so it survives greyscale and deuteranopia. The dye bands are dashed-outline, the Raman band solid-outline, so blue vs green is never carried by hue alone.

**Annotations & callouts**

- Panel A, above the axis, left to right: `Fixable Blue excitation ≈ 350 nm` · `Fixable Blue emission ≈ 450 nm` · `532 nm laser (the only excitation used)` · `Raman Stokes collection window 542.7 – 637.1 nm`.
- Under the Stokes band, ANNOTATION: `derived from 532 nm + crop [370, 3100] cm⁻¹ — not a stored value`.
- Dimension line: `≈ 93 nm of empty spectrum (derived)`.
- Struck-out text: ~~`assumed: the dye fluoresces at 532 nm`~~ · chip: `✓ CORRECTED 2026-07-05`.
- Panel A top-left: `SCHEMATIC — NOT MEASURED` (band shapes are illustrative; the four wavelengths are not).
- Axis title, centred beneath: `Wavelength (nm)`.
- Fork arrow labels: left — `so the label is independent → not circular`; right — `so the stain's chemistry is invisible → prediction is indirect`.
- Chain box headings and bodies:
  - `1 · A cell has chemistry` / `protein · lipid · nucleic acid · glycogen`
  - `2 · 532 nm Raman reads that chemistry` / `Raman scattering is linear in concentration (to first order)`
  - `3 · WEAK LINK — the stain reports a state Raman cannot see` / `live/dead, SA-β-gal, EdU, p16/p21/γH2AX are not themselves Raman-visible`
  - `4 · So Raman predicts the stain — really, but modestly` / `ρ ≈ 0.42 (continuous, unitless) · AUC ≈ 0.69 (binary, unitless) · single batch, random k-fold`
- Callout box, two lines: `Label noise — every point in a cell inherits the whole-cell mean FL (cells.py:240); this caps the achievable correlation.` / `Confound — cell size: the live/dead baseline already exploits dead-cell size.`
- Footnote, bottom-left of Panel B in ANNOTATION `INK-2`: `Spec requires this be demonstrated, not assumed: permutation + TOST equivalence gate, expected verdict "certified clean, empty mask" — SPECIFIED, NOT BUILT.`
- Second footnote line: `Downstream consequence: raw and preprocessed spectra now reported co-primary (coprimary.py).`

**Deliberately omitted**

- The manufacturer's true excitation/emission spectra — not in the repo; approximate positions are all that is claimed.
- A second y-axis or any intensity units on Panel A — nothing on that axis is a measured intensity.
- The 550 / 1090 cm⁻¹ glass-substrate bands — a real caveat, but a different one (substrate misinterpretation, not label independence); belongs to the spectrum figures.
- The permutation/TOST gate drawn as a flow — one footnote line carries it; drawing it would add a third panel.
- The full band-assignment inventory behind link 1 — that is F05's job; here it is four words.
- Chain-link imagery, padlocks, or any "evidence" iconography — decorative glyphs are banned (§1.5).

**Data / assets needed**

None — fully schematic, and every number is already verified in-repo (`configs/config.yaml:23,60`; `RESEARCH_NOTEBOOK.md:9595,9646–9662`; `docs/superpowers/specs/2026-07-19-ml-plan-revision-and-chemical-priors.md:147–149,169,299`; `docs/superpowers/specs/2026-07-15-ml-tab-design.md:24,148,§10.1`; `docs/superpowers/specs/2026-07-14-per-point-fl-colocalization-design.md:20–30`; `src/raman/analysis/coprimary.py`; `src/raman/imaging/cells.py:240`). Optional upgrade if the presenter wants it: the vendor's published Fixable Blue excitation/emission curves, which would let the two dye bands become real spectra and the `SCHEMATIC — NOT MEASURED` mark be dropped — `[PLACEHOLDER — presenter to supply]`.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide, white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left, 28 pt: "Raman never sees the stain — the guarantee and the weak link"; "MOTIVATION" and "F04" small grey `#5B6572` top-right. Upper panel (`#F5F7FA` fill, 1 px `#C7CDD6` border): one horizontal axis "Wavelength (nm)", 320–660, ticks 350/450/550/650. On it, two blue `#2E74D9` dashed-outline shaded bumps at 350 nm and 450 nm labelled "Fixable Blue excitation ≈ 350 nm" and "Fixable Blue emission ≈ 450 nm"; a solid green `#17A81A` vertical line at 532 nm labelled "532 nm laser"; a green shaded rectangle from 542.7 to 637.1 nm labelled "Raman Stokes collection window 542.7 – 637.1 nm" with grey subtext "derived from 532 nm + crop [370, 3100] cm⁻¹". A grey dimension line between the emission bump and the green rectangle reads "≈ 93 nm of empty spectrum (derived)". A dashed crimson `#C0392B` arrow with an ✕ crosses out the text "assumed: the dye fluoresces at 532 nm"; beside it a teal `#0F766E` chip "✓ CORRECTED 2026-07-05". Small grey note: "SCHEMATIC — NOT MEASURED". Below, two dark `#1F2937` arrows fork down into a lower row of four equal boxes joined by identical dark arrows: "1 · A cell has chemistry", "2 · 532 nm Raman reads that chemistry", "3 · WEAK LINK — the stain reports a state Raman cannot see" (this box outlined crimson `#C0392B` with a small crimson "!" OPEN badge), "4 · So Raman predicts the stain — really, but modestly (ρ ≈ 0.42, AUC ≈ 0.69)". A callout under box 3 lists "Label noise — whole-cell mean FL per point" and "Confound — cell size". Bottom strip, green 3 px left rule: "532 nm neither excites nor collects the stain — which is exactly what makes the label independent, and exactly what makes the prediction indirect."

---

### F05 — Eleven hours buys one field: why acquisition is targeted, not raster

**Section:** Motivation · **Priority:** supporting · **Type:** before/after pair (dense raster over one field vs sparse per-cell points over many cells) with a small cells-vs-density budget table

**Why this figure exists**

The audience's unspoken question at this point in the talk is "if Raman is so informative, why not just scan everything?" — and the honest answer is a number the project actually logged rather than a hand-wave: one pilot area scan, 82 × 82 points over a single 300 × 300 µm field, took about 11 hours. At that rate an ML-sized dataset (thousands of cells) is physically unreachable, so the laser has to be aimed, which is precisely what all the segmentation, gating, focal-banding and point-list-export machinery in this app exists to do. Without this figure the software looks like convenience tooling instead of the only way the dataset exists. The second half of the figure keeps the talk honest twice over: it shows that once you are aiming, points-per-cell trades directly against cell count (a budget decision the app computes live), and it prints the caveat that the time model counts spectrometer integration only, so every number on the slide is a lower bound on wall clock.

**The one takeaway**

*The same 6,724 spectra are either one 300 × 300 µm raster field or roughly 1,344 targeted cells at 5 points each — so points-per-cell versus cell count is the real budget decision.*

**What it must show**

- The pilot raster, as logged: `82 × 82 over 300 × 300 µm; 5 accumulations × 1 s; ~11 h acquisition` — verbatim from `configs/config.yaml:24` (map id `huh7_singlecell_5_26_26`, Huh7, session date 2026-05-25, `Zeiss EC Epiplan-Neofluar Dic 20x / 0.5`, `laser_nm: 532`, `configs/config.yaml:20–24`).
- The derived grid totals: **82 × 82 = 6,724 spectra**; per-spot time **1 s × 5 accumulations = 5 s/spot**; grid pitch **300 / 82 = 3.66 µm** (the repo's own `um_spacing_convention: "extent_over_size"`, `configs/config.yaml:33`). Label these as arithmetic from `config.yaml:24`, not as separate logged values.
- The honesty evidence, derived: the app's implemented model `time = spots × integration × accumulations` gives **6,724 × 5 s = 33,620 s = 9.3 h**, against the **~11 h** logged. The ~1.7 h gap is the excluded overhead. Print this as "integration-only model 9.3 h vs ~11 h logged" and mark it derived.
- The targeted alternative: **`points_per_cell: 5`** — "Raman points placed INSIDE each cell" (`configs/config.yaml:180`) — and the respend arithmetic **6,724 ÷ 5 = 1,344 cells**.
- Real achieved scale under targeting: **2,044 cells / 5,239 measured points ≈ 2.56 points/cell** on one real 1.6 GB session (`RESEARCH_NOTEBOOK.md:4096` and `:4147`); **737 / 2,051 (36 %)** measured cells carried only a single point (`RESEARCH_NOTEBOOK.md:4153`); that well is `HDF7_2D_26`, 2,051 cells across six focal bands (`RESEARCH_NOTEBOOK.md:1763`).
- The budget table, at 5 s/spot over the app's default 2 h budget (`default_time_budget_min: 120`, `configs/config.yaml:205`): 2 h = 7,200 s = **1,440 spectra**. Rows (floor division, exactly as `sensor_placement.cells_within_budget` computes it, `src/raman/targeting/sensor_placement.py:109–116`): 1 pt/cell → 1,440 cells · 5 → 288 · 10 → 144 · 36 → 40 · 50 → 28. The 36 / 40 / 50 rows match the pre-registered table in `docs/planning/optimal_sensor_placement_raman_plan.md:95–101` verbatim.
- The honesty rule, printed: `time = spots × integration × accumulations`, integration only, **excludes stage travel, CCD readout and per-band refocus** — "an honest lower bound on wall-clock, not a wall-clock prediction" (`src/raman/core/acquisition_time.py:4–14`; UI string at `src/raman/targeting/targeting_sensor_placement.py:447–449`).
- Physical floor on point spacing: laser spot **Ø ≈ 1.3 µm** = 1.22 · λ / NA at 532 nm / 0.5 NA (`configs/config.yaml:197–198`; implemented `src/raman/targeting/targeting_registration.py:65–68`). Markers in both panels are drawn far larger than this, so both panels must carry `point markers not to scale`.
- **Unverified — must be drawn as a placeholder:** the number of cells inside the pilot 300 × 300 µm field is not recorded anywhere in the repo. Draw literally `[PLACEHOLDER — presenter to supply]`.
- **Corrections to the supplied research material** (apply these): the acquisition-time honesty entry is at `RESEARCH_NOTEBOOK.md:10265–10293`, not 10203–10222; the HDF7_2D_26 well line is `:1763`, not `:1702`; the 2,044 / 5,239 figures are at `:4096`, not `:4035`.

**Layout**

Canvas 13.333 × 7.5 in. Title band at top: `Eleven hours buys one field: why acquisition is targeted, not raster` (TITLE 28 pt, left margin 0.55 in), `MOTIVATION` right-aligned ANNOTATION caps in `INK-2`, `F05` in ANNOTATION mono above it. Body occupies y = 1.30 → 6.55 in. **No locator inset** — this is a Motivation figure, so the bottom-right 2.60 × 0.52 in region stays empty.

Three equal panels across, 4 + 4 + 4 columns, each ≈ 3.88 in wide, 0.30 in gutters. Reading order A → B → C.

**Panel A (left, ≈ 30 % of canvas) — "One raster field."** A square field of view filling the panel top, 2.85 × 2.85 in, representing **300 × 300 µm**, fill `BF` `#E9EBEE`, 1 px `#8C9196` border. Inside it, a square lattice of small filled green disks drawn **decimated** (about 26 × 26 drawn) with the annotation `grid drawn decimated — 6,724 real points`. A 100 µm scale bar (drawn length = 0.95 in, i.e. one third of the field width) sits bottom-left inside the field with the label `100 µm`. Overlaid centre-top inside the field, in `INK-2`: `cells in this field: [PLACEHOLDER — presenter to supply]`. Beneath the field, a three-line stat block (LABEL for numbers, ANNOTATION for provenance).

**Panel B (centre, ≈ 30 %) — "Targeted points, many cells."** The same 2.85 × 2.85 in square, same fill and border, but representing **900 × 900 µm** (3× the linear extent, 9× the area) — so its 100 µm scale bar is drawn at 0.32 in, visibly one third of Panel A's. A dashed 0.95 × 0.95 in square inside the top-left quadrant is labelled `Panel A field (300 × 300 µm)`. Roughly 14 cell glyphs (Huh7-style, near-circular, aspect ≈ 1.1, width ≈ 0.30 in) are scattered across the field; each carries **5** filled green points. One cell is drawn `EXCLUDED` (hatched + ✕) and labelled `gated out`. Beneath the field, the same three-line stat block. A dataflow arrow (2 px `INK-2`, open 30° V-head) spans the A→B gutter at field mid-height carrying the payload label `6,724 spectra` in ANNOTATION mono.

**Panel C (right, ≈ 30 %) — the budget.** Top two thirds: a five-row table, hairline `RULE` rows only, no fills, no zebra. Header `At 5 s/spot, a 2 h session = 1,440 spectra` (HEAD). Columns: `Points per cell` (right-aligned) · `Cells in 2 h` (right-aligned) · `Objective` (left-aligned). Rows 1 / 5 / 10 / 36 / 50 → 1,440 / 288 / 144 / 40 / 28. The `5` row is tagged `app default` in ANNOTATION; a light vertical brace groups rows 1–10 as `cell-level classification` and rows 36–50 as `within-cell field reconstruction`. Bottom third: the honesty box — a `PANEL`-filled rectangle with a 1 px `RULE` border, no shadow, holding four short lines.

**Color & style application**

- `RAMAN-532` `#17A81A` (dark `#3FD13F`) — every laser point in both panels, drawn in the **acquired** state (filled disk, no stroke, 1 px `PAPER` halo ring). Both panels really ran, so one state serves both and no legend is needed. Also the 3 px left rule of the TAKEAWAY strip.
- `CELL-EDGE` `#E8B10A` (dark `#F5C534`) — 2 px closed cell outlines in Panel B only. Never a fill.
- `BF` fill `#E9EBEE` / stroke `#8C9196` (dark `#232A32` / `#9AA3AC`) — both field-of-view squares and the cell-glyph interiors: this is the brightfield frame the laser is aimed inside.
- `EXCLUDED` `#98A1AC` + 45° hatch + `✕` (dark `#6E7883`) — the one gated-out cell in Panel B.
- `INK` `#1F2937` — title, panel letters, table numbers, the takeaway. `INK-2` `#5B6572` — scale-bar labels, units, provenance lines, the placeholder string, the dataflow arrow.
- `RULE` `#C7CDD6` — table hairlines, panel borders, the honesty-box border. `PANEL` `#F5F7FA` — honesty-box fill.
- Motifs reused: **laser-spot glyph** (§6.3, in its not-to-scale variant), **cell glyph** (§6.1, Huh7 near-circular), **dataflow arrow** (§6.7). No `PROBLEM` red anywhere — the lower-bound caveat is a disclosure, not a defect.
- Dark variant: swap paper/panel/rule/ink to the dark column and green → `#3FD13F`, amber → `#F5C534`; hatch angles, dash patterns and layout identical.

**Annotations & callouts**

- Panel letters: `A`, `B`, `C` (HEAD, outside each panel's top-left).
- Panel A heading: `Dense raster — one field`
- Panel A in-field: `cells in this field: [PLACEHOLDER — presenter to supply]` · `grid drawn decimated — 6,724 real points` · `100 µm`
- Panel A stat block: `82 × 82 = 6,724 spectra · 300 × 300 µm · pitch 3.66 µm` / `1 s × 5 accumulations = 5 s/spot · ~11 h logged` / `integration-only model gives 9.3 h (derived)` / `configs/config.yaml:24 · Huh7 · 20× / 0.5 NA · 532 nm`
- A→B arrow payload: `6,724 spectra`
- Panel B heading: `Targeted points — many cells`
- Panel B in-field: `Panel A field (300 × 300 µm)` · `gated out` · `100 µm`
- Panel B stat block: `5 points/cell → the same 6,724 spectra = 1,344 cells` / `achieved on one real session: 2,044 cells / 5,239 points ≈ 2.56 points/cell` / `configs/config.yaml:180 · RESEARCH_NOTEBOOK.md:4096, 4147`
- Shared footnote under A and B: `point markers not to scale — true laser spot Ø ≈ 1.3 µm (1.22 λ / NA, 532 nm / 0.5 NA)`
- Panel C table header: `At 5 s/spot, a 2 h session = 1,440 spectra`; column heads `Points per cell` · `Cells in 2 h` · `Objective`; brace labels `cell-level classification` and `within-cell field reconstruction`; row tag `app default` on the `5` row.
- Honesty box: `Time model: spots × integration × accumulations` / `Integration only — excludes stage travel, CCD readout, per-band refocus` / `An honest lower bound on wall clock, not a prediction` / `src/raman/core/acquisition_time.py`
- Takeaway strip: `The same 6,724 spectra are either one 300 × 300 µm raster field or ~1,344 targeted cells at 5 points each — so points-per-cell versus cell count is the real budget decision.`

**Deliberately omitted**

- A real micrograph in either panel — the geometry is the argument, and a photo would import a cell count the repo cannot certify.
- The focal-Z banding story (six bands, 73.7 µm warp) — it is a separate figure and would double the object count here.
- Blank/negative-control points (`blank_count: 10`) — real, but not part of the density-versus-count trade.
- The grid-spacing / spot-independence ratio warning (`grid_spacing_um: 3.0`, warn below ~2× spot) — one line of physics is enough; the ratio belongs to the sensor-placement figure.
- A colour legend — two mark types (green disk, amber outline) are directly labelled in place.

**Data / assets needed**

None that must be exported: every number is already in the repo and listed above. The presenter must supply exactly one thing — **the cell count inside the pilot 300 × 300 µm field** of map `huh7_singlecell_5_26_26` (`configs/config.yaml:20–24`), which is not recorded anywhere in the repository. Until supplied, the string `[PLACEHOLDER — presenter to supply]` is drawn literally. Optional upgrade, if the presenter wants Panel B non-schematic: a screenshot of the Targeting Setup point-preview overlay on session `Save_Session_21` / well `HDF7_2D_26` (`RESEARCH_NOTEBOOK.md:1763`), placed at ≥300 ppi with a 1 px `RULE` border.

**Prompt for a graphics AI**

Draw a flat, 2D, 16:9 scientific slide, 13.333 × 7.5 in, white `#FFFFFF`, Inter font, no shadows, no 3D, no icons. Top-left title in 28 pt semibold `#1F2937`: "Eleven hours buys one field: why acquisition is targeted, not raster"; right-aligned 13 pt "MOTIVATION" and "F05" in `#5B6572`. Three equal panels labelled A, B, C. Panel A: a 2.85 in square filled `#E9EBEE` with a 1 px `#8C9196` border, containing an evenly spaced square lattice of small filled `#17A81A` dots, a 100 µm scale bar one third the field width, and grey text "cells in this field: [PLACEHOLDER — presenter to supply]". Panel B: an identical square but with a 100 µm scale bar only one ninth the field width, a dashed grey square labelled "Panel A field (300 × 300 µm)", about 14 rounded cell outlines stroked 2 px `#E8B10A` filled `#E9EBEE`, each holding 5 filled `#17A81A` dots, and one cell instead drawn grey `#98A1AC` with 45° hatching and an ✕. A grey arrow between A and B carries the label "6,724 spectra". Panel C: a hairline table `#C7CDD6`, rows 1/5/10/36/50 against 1,440/288/144/40/28, plus a bordered light-grey caveat box. Bottom full-width sentence with a 3 px `#17A81A` left rule.

---

### F06 — The platform: one spectrum, a registry of stain models, a qualified multiplex

**Section:** Motivation · **Priority:** core · **Type:** left/right schematic (physical staining route vs virtual route) with a qualifier stack attached to each predicted score

**Why this figure exists**

The audience arrives assuming this is a viability study, because live/dead is the only stain that has been worked end-to-end. This figure states the actual scope in the project's own words — *predict many fluorescent stains from a single cell's Raman spectra* (`docs/superpowers/specs/2026-07-15-ml-tab-design.md` §1) — and shows why the physical route structurally cannot deliver the same thing: in this app's data model a stain panel is **one multichannel FL acquisition**, a single tiff of N channel planes at the same field of view as the brightfield, and fixation/stain/wash are irreversible events on the well. Without the figure, the first question in the room is "so it's a cheaper LIVE/DEAD kit?", and the second is "why should I believe a predicted number?" The qualifier stack answers the second in advance: the spec's own rule is that *a predicted score must never masquerade as ground truth* (§11). It must read as a specification, not a product — the registry currently holds zero models, and no `analysis/ml/` package exists in `src/raman/`.

**The one takeaway**

*Measure Raman once on unstained cells and fan that one spectrum across a registry of per-stain models — but every predicted score ships with calibration, a conformal interval, an out-of-distribution abstain and a trust badge, or it does not ship.*

**What it must show**

- **Left, physical route (destructive, N-limited).** Unstained cell → `Fix · Stain · Wash` (recorded as irreversible timeline events: *unfixed vs X% PFA*, dye list, buffer + number of washes + volume — `2026-07-14-experiment-plate-architecture-design.md` §4.2, §5) → **one** multichannel FL acquisition: a single tiff with N channel planes at the same FOV as the BF, **no registration**, with a hard dimension gate — if the FL frame size differs from the BF (H, W) the FL is rejected (`2026-06-19-multichannel-fl-assignment-design.md` §3). Terminates in a `PROBLEM` struck-out arrow: the cells are consumed.
- **The physical ceiling is spectral, not budgetary.** All N stains must be simultaneously separable in that one acquisition. The one stain in use, Thermo Fixable Blue, is UV-excited ~350 ex / ~450 em — chosen precisely because it is spectrally separate from the 532 nm Raman excitation (`ml-tab-design` §10.1). **Practical maximum N on this microscope: `[PLACEHOLDER — presenter to supply]`** — the repo fixes the mechanism but never states an N.
- **Right, virtual route.** Same unstained cell, no fix/stain/wash. Laser spot **532 nm, Ø ≈ 1.3 µm** (1.22·λ/NA at 532 nm / 0.5 NA, `configs/config.yaml:198`), **5 Raman points per cell** (`configs/config.yaml:180`, `targeting.points_per_cell: 5`), objective `Zeiss EC Epiplan-Neofluar Dic 20x / 0.5` (`configs/config.yaml:22`), 1024 spectral channels (`configs/config.yaml:31`).
- **The fan-out.** One spectrum → **all registered stain models** → a per-cell **virtual multiplex vector**; predicted scores become per-cell columns of the same shape as measured readouts, tagged "predicted" with the model's validation attached (`ml-tab-design` §11).
- **The qualifier stack (the point of the figure), verbatim from §11:** calibration / reliability curve (isotonic recalibration if needed) · per-cell **conformal prediction interval** · **applicability-domain / novelty check that abstains** on out-of-distribution cells · **trust badge** — *validated cross-batch / within-batch-only / experimental*.
- **The FL-leak guard**, drawn as a `FIX` chip on the input arrow: when the target is a FL/stain readout, that stain's FL — scalar *or* image channel — is **never** a model input (`ml-tab-design` §3).
- **The non-destructive loop** the physical route cannot offer: return to the same glued coverslip on later dates; the brightfield is the fixed reference frame, only the image→stage mapping and focus surface are re-fit, and previously-measured cells are automatically excluded (`docs/research/2026-07-15-lab-summary-challenges-and-approach.md`, "Returning to a sample over time"). This is a shipped workflow.
- **Build status, stated on the graphic.** `Registered stain models today: 0.` The registry, the fan-out panel and every predicted column are designed, not built; the only supervised estimator anywhere in `src/` is a spatial-kriging `GaussianProcessRegressor` in `analysis/field_reconstruction.py`, which predicts a chemistry field, not a stain (`2026-07-19-ml-plan-revision-and-chemical-priors.md` D1). Verified: no `analysis/ml/` package exists.
- **The honest cost, one line only, on the live/dead row.** Continuous FL-score regression **ρ ≈ 0.42**; binary **ROC-AUC ≈ 0.69**; **n ≈ 1600 cells, single batch, random k-fold (not grouped)** (`ml-tab-design` §1, §10.1). The winner was selected by argmax over the same pooled out-of-fold metric it reports, with no outer held-out split, so ρ ≈ 0.42 is an **upper bound**, not the platform's accuracy (`docs/planning/REVIEW_FINDINGS.md:174`). Class balance ≈ 7 % positive, which is why the continuous score is the sound target (`experiments/livedead_ml_experiment.py` docstring). Badge on this row: **within-batch-only**.

**Layout**

Canvas 13.333 × 7.5 in. Title band top-left, `F06` in ANNOTATION mono top-right above the right-aligned section tag `MOTIVATION`. **No locator inset** (Motivation section) — the 2.60 × 0.52 in rectangle at bottom-right stays empty.

Body y = 1.30 → 5.95 in, two panels side by side, both `PANEL` fill with 1 px `RULE` border, inner padding 0.18 in.

- **Panel A — x 0.55 → 4.90 in (≈ 33 % of live width).** Single vertical chain, top→bottom, five stops: (1) Huh7 cell glyph, aspect ≈ 1.1, label `Unstained cell`; (2) `INK` causality arrow → box `Fix · Stain · Wash` with a 1.5 px `HUMAN` left accent bar; (3) causality arrow → box `One multichannel FL acquisition` with an `INSTRUMENT` left accent bar; (4) an output row of three 0.30 in fluorescence tiles — `FL1` tinted, `FL2` tinted, and a third drawn in the `BLANK` encoding (no fill, dashed `INK-2` outline); (5) below the cell, a 2 px `PROBLEM` dashed arrow with a `✕` at its midpoint, going nowhere.
- **Panel B — x 5.20 → 12.78 in (≈ 62 %).** Reads left→right in four columns. **B1 (x 5.38–6.60):** the same cell glyph with a filled `RAMAN-532` laser-spot disk on it and a dimension line `Ø 1.3 µm`. **B2 (x 6.60–7.90):** a `RAMAN-532` spectrum sparkline, aspect 4:1, no axis box, x = Raman shift increasing left→right. **B3 (x 8.00–10.10):** three stacked architecture layer-blocks = the registry, each with a 4 px `SOFTWARE` left accent bar and a 4 px vertical-hatched `NEUTRAL-3` BUILD-STATUS stripe along its bottom edge with `SPECIFIED, NOT BUILT` in ANNOTATION caps at bottom-right of the block. Three dataflow arrows (2 px `INK-2`, open 30° V-head) fan from B2 into the three blocks; one `FIX` chip sits on that fan. **B4 (x 10.20–12.60):** for each registry row, a `PREDICTED` mark — dashed `RAMAN-532` open ring on a short 0–1 scale — followed by the four-item qualifier stack. The stack is drawn **full-size and labelled only on row 1** (live/dead); rows 2 and 3 carry the same four ticks unlabelled, in `NEUTRAL-3`. **Return loop:** a 2 px `INK-2` dataflow arrow leaving B4's bottom edge, running beneath B2–B3 and curving back into the cell in B1.
- **Provenance line** in ANNOTATION `INK-2` at y = 6.10 in, spanning x 0.55 → 9.60 in only (bottom-right stays empty).
- **Takeaway strip** from y = 6.65 in, height 0.45 in, full width, with a 3 px `RAMAN-532` left rule.

Object count: 5 in A, 7 in B. Nothing else.

**Color & style application**

- `BF` `#E9EBEE` fill / `#8C9196` stroke — both cell glyphs' bodies, and the "same field of view as brightfield" reference in Panel A. `CELL-EDGE` `#E8B10A`, 2 px closed outline only — the cell boundaries in both panels. The cell is **never** recoloured between routes: it is the same cell.
- `RAMAN-532` `#17A81A` — the laser spot (filled disk, 1 px `PAPER` halo), the spectrum sparkline (1.5 px polyline), the takeaway rule, and, in its one licensed reuse, the `PREDICTED` marks (dashed stroke, **open** ring — never filled, so prediction can never be confused with `MEASURED`).
- `FL1` `#2E74D9` — the live/dead channel: the physical FL tile (35 % tint fill, 1 px border) in A and the live/dead registry row's label in B. `FL2` `#C24BB8` — any second/other stain: the second physical tile and the proliferation / SA-β-gal rows, separated from each other by row position and direct text label, not hue.
- `BLANK` (no fill, `#5B6572` dashed 1.5 px) — the physically unobtainable Nth channel. Emptiness is the encoding.
- `HUMAN` `#A8623C` accent bar — `Fix · Stain · Wash` (a manual, operator-owned step). `INSTRUMENT` `#3A3F45` accent bar — the FL acquisition. `SOFTWARE` `#46618C` accent bar — the three registry layer-blocks.
- `PROBLEM` `#C0392B` — **only** the struck-out dashed arrow and its `✕` in Panel A. It is a struck-through element, never a same-shape sibling of a green mark (deuteranopia rule).
- `FIX` `#0F766E` — **only** the filled rounded `GUARD ✓` chip carrying the FL-leak rule.
- `NEUTRAL-3` `#98A1AC` vertical hatch — the BUILD-STATUS stripe, `SPECIFIED, NOT BUILT`. `NEUTRAL-1..4` + `INK`/`INK-2`/`RULE`/`PANEL` — all structure, arrows and secondary type.
- Motifs reused unchanged: cell glyph (§6.1), laser-spot glyph (§6.3), spectrum sparkline and its fluorescence-tile counterpart (§6.4), dataflow vs causality arrows and the struck-out path (§6.7), fix badge (§6.9), architecture layer-block with BUILD-STATUS stripe (§6.11). No nucleus glyph, no gate diamond, no swimlanes.

**Annotations & callouts**

Title: `The platform: one spectrum, a registry of stain models, a qualified multiplex`

Panel A (heading, HEAD): `A   Physical staining route`
- `Unstained cell`
- `Fix · Stain · Wash` / sub: `unfixed vs X% PFA · dye(s) · buffer, n washes — irreversible`
- `One multichannel FL acquisition` / sub: `single .tiff, N channel planes, same field of view as brightfield`
- `FL frame size must equal BF (H, W), or the FL is rejected`
- Tile labels: `Live/dead — Fixable Blue (~350 ex / ~450 em nm)` · `Second stain` · `Nth stain — must be spectrally separable in the SAME acquisition`
- `Practical maximum N on this microscope: [PLACEHOLDER — presenter to supply]`
- Struck-out arrow: `✕  Cells consumed — no second panel on these cells`

Panel B (heading, HEAD): `B   Virtual staining route` + status chip `SPECIFIED, NOT BUILT`
- `Same cell — no fix, no stain, no wash`
- `532 nm · Ø 1.3 µm · 5 Raman points per cell`
- `One label-free spectrum set — Raman shift (cm⁻¹), intensity (CCD counts)`
- `Stain-model registry` / `Registered stain models today: 0`
- Rows: `Live/dead` · `Proliferation` · `SA-β-gal / marker antibodies`
- `GUARD ✓  the target stain's own FL is never a model input`
- `Predicted score per stain (unitless) — one per-cell column, tagged "predicted"`
- Qualifier stack (row 1, labelled): `Calibration — reliability curve, isotonic if needed` / `Conformal prediction interval, per cell` / `Applicability domain — ABSTAIN if out of distribution` / `Trust badge — validated cross-batch / within-batch-only / experimental`
- Live/dead row, honest cost: `Only worked example: ρ ≈ 0.42 (continuous), ROC-AUC ≈ 0.69 (binary) · n ≈ 1600 cells, single batch, winner picked on the reported metric → upper bound · badge: within-batch-only`
- Return loop: `Non-destructive — return to the same glued coverslip later; previously-measured cells auto-excluded`

Provenance line: `Spec: ml-tab-design §1 · §3 · §11 · concept precedent: Rivenson et al. 2019, Nat Biomed Eng 3:466–477`

Takeaway strip: `Fan one label-free spectrum across a registry of stain models — but a predicted score ships only with its calibration, conformal interval, OOD abstain and trust badge.`

**Deliberately omitted**

- The model zoo, auto-HPO and LOBO validation internals — that is F-series ML, not the value proposition.
- Reagent cost, protocol hands-on time, photobleaching rates — not in the repo; a placeholder for each would swamp the graphic.
- The 82 × 82 / 300 × 300 µm / ~11 h dense reference acquisition — belongs to the targeting-economics figure.
- The uncertainty-as-ensemble-weight extension (§11 last bullet) — a second sentence, therefore a second figure.
- napari/Qt panel chrome and the plate/well hierarchy — the figure is about the transform, not the UI.

**Data / assets needed**

None — fully schematic, no measured data plotted. Every number drawn is a literal from `configs/config.yaml` (lines 22, 23, 31, 180, 198), `docs/superpowers/specs/2026-07-15-ml-tab-design.md` (§1, §3, §10.1, §11), `docs/superpowers/specs/2026-06-19-multichannel-fl-assignment-design.md` (§3), `docs/superpowers/specs/2026-07-14-experiment-plate-architecture-design.md` (§4.2, §5), `docs/planning/REVIEW_FINDINGS.md:174`, and `experiments/livedead_ml_experiment.py`. The presenter must supply exactly one value: **the practical maximum number of stains multiplexable in one FL acquisition on this microscope**, drawn until then as `[PLACEHOLDER — presenter to supply]`.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in vector slide, white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left, `F06` and `MOTIVATION` top-right; leave the bottom-right 2.6 × 0.5 in empty. Two `#F5F7FA` panels, 1 px `#C7CDD6` borders. **Left (33 %), "A Physical staining route":** a round cell outlined 2 px `#E8B10A`, filled `#E9EBEE`; a `#1F2937` arrow down to a box "Fix · Stain · Wash" (left bar `#A8623C`), then "One multichannel FL acquisition" (left bar `#3A3F45`), ending in three small squares — `#2E74D9` tint, `#C24BB8` tint, one empty with a dashed `#5B6572` outline. A dashed `#C0392B` arrow with an `✕` leaves the cell: "Cells consumed". **Right (62 %), "B Virtual staining route":** the same cell with a filled `#17A81A` dot ("Ø 1.3 µm"); a green `#17A81A` sparkline; three grey arrows fanning into three stacked blocks — Live/dead, Proliferation, SA-β-gal — each with a `#46618C` left bar and a hatched grey bottom stripe "SPECIFIED, NOT BUILT"; a teal `#0F766E` chip "GUARD ✓ the target stain's own FL is never a model input"; then dashed green open rings for predicted scores, each with a four-line stack (calibration / conformal interval / OOD abstain / trust badge). A grey arrow loops back to the cell: "Non-destructive". Print "Registered stain models today: 0".

---

### F07 — Where this sits: label-free-to-readout prior art and the empty square

**Section:** Motivation · **Priority:** supporting · **Type:** 2-axis positioning map (input modality x output readout) with cited prior work placed and the target cell marked

**Why this figure exists**
Every audience for a virtual-staining talk is silently asking two questions: "hasn't Google already done this?" and "why Raman instead of just looking at the cells?" This figure answers both in one frame — image-to-stain prediction is a settled field (In Silico Labeling, fnet, Rivenson), spectrum-to-omics prediction is a settled field (Raman2RNA, BLEEP), and the square this project occupies is genuinely empty, as the project's own cited review states: the missing-modality transformer literature and the Raman virtual-staining literature "are largely disjoint" (`docs/research/2026-07-15-percell-image-token-lit-review.md:73`). It also pre-empts the "why not just brightfield?" objection with the strongest available evidence — Raman2RNA found morphology alone was a weak predictor at cosine < 0.15 (same file, lines 15, 71, 103), which is exactly why brightfield is an optional token here and Raman is primary. Without this slide the contribution reads as an incremental reimplementation of 2018 work, and the brightfield-token design choice looks arbitrary rather than literature-forced.

**The one takeaway**
*Predicting stains from images and predicting omics from Raman are both done — a Raman-primary, multi-stain, missing-modality token model is the square nobody has filled, and morphology alone will not fill it.*

**What it must show**

- A 4-column × 3-row category grid. **X = input modality (ordered categories, increasing molecular specificity left→right)**; **Y = output readout (ordered categories, increasing readouts per trained model bottom→top)**.
- X columns, left→right, with these literal headers:
  1. `Transmitted-light / brightfield image`
  2. `Autofluorescence or H&E image`
  3. `Single-cell Raman spectrum`
  4. `Raman (532 nm) + optional brightfield token`
  (532 nm is this project's only excitation — `configs/config.yaml:23`, `laser_nm: 532`.)
- Y rows, bottom→top, with these literal labels:
  1. `One target per model (1 readout / model)`
  2. `Many stains, one model (n readouts / model)`
  3. `Whole-omics vector (all measured genes / model)`
- Six prior-art chips, each placed in exactly one cell. All six are verified in `docs/research/2026-07-15-percell-image-token-lit-review.md` (lines given) or `docs/research/literature-review-spatial-single-cell-raman-ml.md`:
  - **R1C1 fnet** — Ounkomol et al., *Nat Methods*, 2018. Per-structure U-Net regressors from brightfield, one model per target (lit-review lines 69, 156).
  - **R2C1 In Silico Labeling** — Christiansen et al., *Cell*, 2018. Multiple fluorescent labels (nuclei, viability, cell type) from transmitted-light z-stacks; the canonical many-stains-from-one-label-free-input reference (lines 68, 155).
  - **R1C2 Rivenson et al.** — *Nat Biomed Eng*, 2019. GAN maps tissue autofluorescence to an H&E-equivalent stain (lines 70, 157).
  - **R3C2 BLEEP** — NeurIPS, 2023. H&E histology → spatially resolved gene expression by bi-modal contrastive retrieval (lines 63, 73, 148).
  - **R1C3 Random-forest single-cell Raman** — Kanno et al., *iScience*, 2021. Six prokaryotes separated at `98.8 ± 1.9 % (accuracy)` with minimal preprocessing (`literature-review-spatial-single-cell-raman-ml.md:86–91`).
  - **R3C3 Raman2RNA** — Kobayashi-Kirschvink et al., *Nat Biotechnol*, 2024. Full transcriptome from Raman via a shared latent space, **Raman only at inference** — "the closest analog" (lines 71, 152).
- **R2C4 = the target cell**, drawn as the only marked cell in column 4: `This platform — Raman-primary token fusion · optional BF token · multi-stain heads · degrades to Raman-only`. Design source: `docs/superpowers/specs/2026-07-15-ml-tab-design.md` §6 (per-Raman-point tokens, modality dropout + learnable missing-BF token, swappable per-stain heads).
- A **BUILD-STATUS stripe** on the target cell reading `SPECIFIED, NOT BUILT` — the ML tab's own status line is "Design (polished, not yet planned or implemented)" (`2026-07-15-ml-tab-design.md:10`).
- The morphology caution, anchored under column 1: `Morphology alone: cosine < 0.15 — a weak predictor (Raman2RNA)`.
- The transfer warning, verbatim, in a footnote strip: `Prior-art numbers do not transfer. Every headline metric here is from Cell Painting / histology / MRI, not Raman-registered BF+FL.` (`2026-07-15-percell-image-token-lit-review.md:108`).
- All 5 remaining grid cells stay visibly empty — no fill, grid hairline only. The emptiness is the argument.

**Layout**
Single panel, no sub-panels. Canvas 13.333 × 7.5 in.

- TITLE band 0.45–1.20 in: title left at x = 0.55 in; `MOTIVATION` right-aligned at x = 12.78 in; `F07` in ANNOTATION mono above it.
- Y-axis label block: x = 0.55 → 2.75 in, row labels right-aligned at x = 2.72 in, vertically centred in their row. Rotated axis title at x = 0.62 in, reading bottom-to-top: `Output readout (ordered categories) →`.
- Grid: x = 2.85 → 12.78 in (9.93 in wide), 4 equal columns of 2.48 in. y = 1.95 → 5.55 in (3.60 in tall), 3 equal rows of 1.20 in. Grid drawn as 1 px `RULE` hairlines only — no cell fills, no outer box on top/right.
- Column headers sit **above** the grid, 1.30 → 1.90 in, centred in each column, wrapping to at most two lines at LABEL size.
- X-axis title centred under the grid at y = 5.72 in: `Input modality (ordered categories, label-free) →`.
- Chips: each chip is a 2.20 × 0.80 in rectangle centred in its cell (0.14 in of clear space on every side). Two text lines inside: name (LABEL, weight 500) then venue + year (ANNOTATION, `INK-2`). Kanno's chip carries a third ANNOTATION line with its accuracy.
- Target cell R2C4: same 2.20 × 0.80 in footprint but drawn as an outline only, with three ANNOTATION lines and a 4 px build stripe along its bottom edge; the words `SPECIFIED, NOT BUILT` in ANNOTATION caps sit just below the stripe, right-aligned to the chip.
- Morphology caution: y = 5.85 → 6.10 in, left-aligned under column 1 (x = 2.85 in), with a short 2 px dashed `PROBLEM` arrow rising from the text to the C1 header.
- Footnote transfer-warning strip: y = 6.15 → 6.55 in, full live width, an OPEN-style badge at x = 0.55 in followed by the verbatim sentence.
- TAKEAWAY strip: y = 6.65 in, height 0.45 in, 3 px left rule in `RAMAN-532`.
- **No locator inset** — this is a Motivation figure; per §5 the bottom-right locator space stays empty and nothing else may occupy it.
- Reading order: column headers left→right, then the eye drops to the six neutral chips, then lands on the single green-outlined cell at the far right of the middle row, then the two cautions.
- Approximate canvas share: title 10 %, grid + chips 62 %, axis labels/headers 12 %, cautions 10 %, takeaway 6 %.

**Color & style application**

- `PAPER` `#FFFFFF` canvas; grid hairlines and chip borders `RULE` `#C7CDD6` at 1 px; empty cells get **no** fill.
- All six prior-art chips: `PANEL` `#F5F7FA` fill, 1 px `RULE` border, name in `INK` `#1F2937`, venue/year and accuracy in `INK-2` `#5B6572`. Prior art is a **non-semantic** category — it gets neutrals, never a reserved hue.
- Target cell R2C4: no fill, 2 px **dashed** (`4,3`) `RAMAN-532` `#17A81A` outline; its text in `RAMAN-532` for the first line, `INK-2` for the two detail lines. This is the licensed use of the reserved green — the cell is a model that predicts *from* Raman. Dashed = not yet built, and it is the only dashed rectangle on the slide.
- Build stripe on the target cell: 4 px, **vertical-hatched** `NEUTRAL-3` `#98A1AC` = SPECIFIED, NOT BUILT (§6.11).
- Morphology caution text and its dashed arrow: `PROBLEM` `#C0392B`, ANNOTATION size. Arrow carries a `✕`-free dashed head — it is a caution pointer, not a struck-out path.
- Transfer-warning badge: OPEN variant of the problem badge — 0.26 in rounded square, `PANEL` fill, 1.5 px `PROBLEM` outline, `!` in `PROBLEM`; the sentence itself in ANNOTATION `INK-2`.
- Takeaway left rule: `RAMAN-532` `#17A81A` (the figure's dominant semantic colour).
- Type: Inter throughout. `configs/config.yaml` and `laser_nm: 532` — if either is shown at all — in JetBrains Mono; otherwise no mono on this slide except the `F07` id.
- **CVD compliance:** green and crimson never encode two arms of one contrast here. Green appears once, as a dashed rectangle outline; crimson appears only as caution text and a badge outline. Greyscale-safe because the target cell is distinguished by dash pattern and by being the only unfilled marked cell, not by hue.
- Motifs reused: architecture layer-block build stripe (§6.11), problem badge OPEN variant (§6.9), dashed `PROBLEM` caution stroke (§6.7).

**Annotations & callouts**

- Title: `Where this sits: label-free-to-readout prior art and the empty square`
- Section tag: `MOTIVATION` · Figure id: `F07`
- X-axis title: `Input modality (ordered categories, label-free) →`
- Column headers: `Transmitted-light / brightfield image` · `Autofluorescence or H&E image` · `Single-cell Raman spectrum` · `Raman (532 nm) + optional brightfield token`
- Y-axis title: `Output readout (ordered categories) →`
- Row labels (top→bottom): `Whole-omics vector (all measured genes / model)` · `Many stains, one model (n readouts / model)` · `One target per model (1 readout / model)`
- Chips: `In Silico Labeling` / `Cell, 2018` · `fnet` / `Nat Methods, 2018` · `Rivenson et al.` / `Nat Biomed Eng, 2019` · `BLEEP` / `NeurIPS, 2023` · `Raman2RNA` / `Nat Biotechnol, 2024` — plus third line `Raman only at inference` · `Random forest on single-cell Raman` / `iScience, 2021` / `98.8 ± 1.9 % (accuracy), 6 prokaryotes`
- Target cell, three lines: `This platform` / `Raman-primary token fusion + optional BF token` / `multi-stain heads, degrades to Raman-only`
- Build stripe caption: `SPECIFIED, NOT BUILT`
- Caution under column 1: `Morphology alone: cosine < 0.15 — a weak predictor (Raman2RNA)`
- Footnote strip: `Prior-art numbers do not transfer. Every headline metric here is from Cell Painting / histology / MRI, not Raman-registered BF+FL.`
- Takeaway: `Image→stain and Raman→omics are both solved; Raman-primary, multi-stain, missing-modality fusion is the empty square — and morphology alone will not fill it.`

**Deliberately omitted**

- DOIs and full author lists on the chips — they are speaker-notes material and would double the text load.
- Pic2Spec (`lit-review:153`, ref 39) — the repo flags it as a future-dated, unverified preprint; an unverifiable citation on a positioning slide is a liability.
- The missing-modality method citations (ModDrop, mmFormer, SMIL, ShaSpec) — they justify *how* the target cell is built, not *where* it sits; they belong in the ML section.
- The live/dead baseline numbers (AUC, ρ) — that is F08's single takeaway; putting a result on a positioning map creates a second takeaway.
- The locator inset — Motivation figures carry none, and the space must stay empty.
- Any arrow implying chronological progression between chips — the map is a coordinate space, not a timeline.

**Data / assets needed**
None measured — the figure is fully schematic and citation-driven. Everything on it is already verified in the repo: `docs/research/2026-07-15-percell-image-token-lit-review.md` (chips, positioning claim line 73, cosine < 0.15 lines 15/71/103, transfer warning line 108, reference list lines 148–157), `docs/research/literature-review-spatial-single-cell-raman-ml.md:86–91` and its reference 1 (Kanno et al., *iScience* 2021, 98.8 ± 1.9 %), `docs/superpowers/specs/2026-07-15-ml-tab-design.md` (§6 token-fusion architecture; status line 10 = design, not implemented), and `configs/config.yaml:23` (`laser_nm: 532`). Presenter supplies nothing except, optionally, the list of intended stain readouts for the target cell's third line (`live/dead · proliferation · SA-β-gal · marker antibodies`, from the ML-tab spec §1) — if a different set is wanted, it is `[PLACEHOLDER — presenter to supply]`.

**Prompt for a graphics AI**
Draw a flat, single-panel 13.333 × 7.5 in positioning map on white `#FFFFFF`, Inter type, no shadows or gradients. A 4-column × 3-row grid of thin `#C7CDD6` hairlines occupies x 2.85–12.78 in, y 1.95–5.55 in; cells have no fill. Column headers above read `Transmitted-light / brightfield image`, `Autofluorescence or H&E image`, `Single-cell Raman spectrum`, `Raman (532 nm) + optional brightfield token`. Row labels at left, top to bottom: `Whole-omics vector (all measured genes / model)`, `Many stains, one model (n readouts / model)`, `One target per model (1 readout / model)`. Place six grey chips (fill `#F5F7FA`, 1 px `#C7CDD6` border, name in `#1F2937`, venue in `#5B6572`): row 2 col 1 `In Silico Labeling / Cell, 2018`; row 3 col 1 `fnet / Nat Methods, 2018`; row 3 col 2 `Rivenson et al. / Nat Biomed Eng, 2019`; row 1 col 2 `BLEEP / NeurIPS, 2023`; row 1 col 3 `Raman2RNA / Nat Biotechnol, 2024`; row 3 col 3 `Random forest on single-cell Raman / iScience, 2021 / 98.8 ± 1.9 % (accuracy)`. In row 2, column 4 only, draw an unfilled rectangle with a 2 px dashed `#17A81A` border labelled `This platform — Raman-primary token fusion + optional BF token, multi-stain heads`, a vertical-hatched `#98A1AC` stripe along its bottom edge, and `SPECIFIED, NOT BUILT` beneath. Below column 1 add `Morphology alone: cosine < 0.15 — a weak predictor (Raman2RNA)` in `#C0392B`. A footnote line reads `Prior-art numbers do not transfer. Every headline metric here is from Cell Painting / histology / MRI, not Raman-registered BF+FL.` Title top-left, `MOTIVATION` top-right, takeaway strip along the bottom with a 3 px `#17A81A` left rule.

---

> **REVISION: MERGE→G02** — F08 is a scope statement about one stain; G02 is the auditable version of the same statement. F27's four reject gates become G02's 'what fills an empty column', which fixes G02's missing so-what and stops F27 reading as a claimed capability.

### F08 — Claim versus evidence: real, modest, and not yet a generalization claim

**Section:** Motivation · **Priority:** core · **Type:** claim-vs-evidence two-column table with a small model-vs-controls bar chart and a caveat gutter

**Why this figure exists**

Every version of this talk opens with "predict many fluorescent stains from one label-free Raman spectrum," and the audience's very next thought is "does it work yet?" The honest answer is a specific, narrow pair of numbers — continuous Spearman ρ ≈ 0.42 and binary ROC-AUC ≈ 0.69 — measured on one stain, one prep, one saved session of 2,044 cells. Without this figure the deck reads as a promise, every later methods slide is heard as defensive, and the first question from the floor ("how many batches?") lands as a gotcha instead of as a point already conceded. Putting the designed-for scope beside the validated-on scope, with the three known sources of optimism printed in the same frame, converts the weakest part of the project into the most credible slide in the deck. It also sets the explicit bar that every later modelling decision — batch-grouped splits, an outer held-out selection loop, an in-app ML tab — is supposed to clear.

**The one takeaway**

*One stain, one batch, 2,044 cells: Raman predicts the Live/Dead readout at ρ ≈ 0.42 — real signal, modest, and not yet a generalization claim.*

**What it must show**

Panel A — the claim-vs-evidence table (4 rows × 2 value columns). All row content verified:

- **Stains.** CLAIM: "Many — live/dead, proliferation, SA-β-gal, marker antibodies" (`docs/superpowers/specs/2026-07-15-ml-tab-design.md` §1, verbatim list). EVIDENCE: "One measured — Live/Dead (Thermo Fixable Blue)" (`experiments/livedead_ml_experiment.py:61`, `FL_CHANNEL = "Live/Dead"`). The senescence arm is a *planned* protocol with unfilled wet-lab values, not acquired data (`docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md` §1, "Date planned").
- **Batches.** CLAIM: "Many plates → leave-one-batch-out." EVIDENCE: "One session — 2,044 cells, 5,239 measured points (≈2.6 points per cell)" (`RESEARCH_NOTEBOOK.md:4096`; ratio 5239/2044 = 2.56, matching the script docstring's "~2.6 points/cell").
- **Validation split.** CLAIM: "Grouped by batch / sample." EVIDENCE: "Random StratifiedKFold over cells — 5 folds × 3 repeats, seed 1234" (`experiments/livedead_ml_experiment.py:58–61` constants, `:134` the split call). Not grouped, not spatial.
- **Where it runs.** CLAIM: "Shipped app, ML tab." EVIDENCE: "`experiments/livedead_ml_experiment.py` — and it currently does not run" (stale `import preprocess` at `:46` while the module lives at `src/raman/imaging/preprocess.py`; `docs/planning/EXTERNAL_REVIEW_2026-07-13.md` S9).

Panel B — model vs controls, three horizontal bars on one Spearman-ρ axis:

- **Raman → Live/Dead (HistGradientBoosting): ρ = 0.42.** Verified `experiments/README.md:57–59`; declared winning family `docs/superpowers/specs/2026-07-15-ml-tab-design.md:64` and `experiments/livedead_ml_quality_experiment.py:19`.
- **Morphology-only (cell area, µm²) — the "is Raman even needed?" control:** value `[PLACEHOLDER — presenter to supply]`. The repo records only that it was beaten, never the number.
- **Permuted labels (negative control):** value `[PLACEHOLDER — presenter to supply]`. **Do not** reuse the ρ ≈ 0.04 / −0.03 collapse at `RESEARCH_NOTEBOOK.md:4223` — that belongs to the per-point FL co-localization experiment, a different study.
- **95 % bootstrap CI on the 0.42 bar:** `[PLACEHOLDER — presenter to supply]`. The script computes one (`boot_ci`, n_boot = 2000, `:141`) but the interval is not written down anywhere in the repo.
- Secondary-metric strip beneath the bars: **binary (FL > gate) ROC-AUC = 0.69** (verified, `experiments/README.md:58`); **PR-AUC = `[PLACEHOLDER — presenter to supply]`**; **≈7 % positives** (verified, `experiments/livedead_ml_experiment.py:16–18` — continuous target primary *because* of that imbalance).

Panel C — the three named sources of optimism, one line each, all verified:

- Best of **nine** regression approaches selected on the *same* pooled out-of-fold ρ it then reports, with no outer held-out split (`docs/planning/REVIEW_FINDINGS.md:174`; the nine are `null, morphology-only, mean→pls, mean→ridge, mean→rf, mean→hgb, allpts→pls, allpts→rf, allpts→hgb` at `experiments/livedead_ml_experiment.py:208–211`).
- Split is random over cells, not grouped — "the single-batch ~0.69 can't estimate generalization" (`docs/planning/REFACTORING_PLAN.md:232–237`).
- Not in the shipped app: a grep of `src/` for `roc_auc`, `cross_val`, `train_test`, `GroupKFold` returns nothing (re-run and confirmed empty); `src/raman/analysis/ml/` does not exist; the only supervised estimator in `src/` is a spatial-kriging `GaussianProcessRegressor` for field reconstruction (`src/raman/analysis/field_reconstruction.py:270,296`; `docs/superpowers/specs/2026-07-19-ml-plan-revision-and-chemical-priors.md` D1).

**Layout**

Canvas 13.333 × 7.5 in. TITLE band 0.45–1.20 in: title left at the 0.55 in margin, `MOTIVATION` right-aligned in ANNOTATION caps `INK-2`, `F08` in ANNOTATION mono `INK-2` above it. BODY 1.30–6.55 in, split **7 + 5** on the 12-column grid.

Left, cols 1–7 (7.06 in wide, full 5.25 in tall) — **Panel A, the table.** A row-header stub 1.5 in wide, then two equal value columns 2.7 in each. One HEAD-size header row (0.55 in): stub blank · `CLAIM — designed for` · `EVIDENCE ON FILE`. Four data rows, ~1.1 in tall each, separated by 1 px `RULE` hairlines only (no vertical rules, no fills, no zebra striping). Row stubs at LABEL weight: `Stains` · `Batches` · `Validation split` · `Where it runs`. Every CLAIM cell carries a 4 px vertical-hatched build-status stripe along its bottom edge with `SPECIFIED, NOT BUILT` in ANNOTATION caps at the cell's bottom-right; every EVIDENCE cell's bottom edge is clean. The `Stains` row is the only one with graphics: in the CLAIM cell, four 0.30 in fluorescence tiles in a row, the first solid, the other three vertically hatched; in the EVIDENCE cell, a single solid tile.

Right, cols 8–12 (4.28 in wide), stacked with a 0.26 in vertical gutter:

- **Panel B, top, 4.28 × 2.55 in.** Three horizontal bars, 0.34 in thick, 0.30 in apart. x-axis = `Spearman ρ, cell-level pooled out-of-fold (unitless)`, range −0.10 to 0.50, ticks at `0.0`, `0.2`, `0.4` only, zero line drawn 1 px `INK` full height. No y-axis spine, no top/right spines, no gridlines. Bars labelled in place, left-aligned above each bar. Bar 1 (top) runs to 0.42, solid, with a horizontal CI whisker whose end-caps are replaced by the placeholder string set beside the bar. Bars 2 and 3 are drawn as 0.9-in-long dashed open stubs terminating in a `?`, each carrying its placeholder string at ANNOTATION size. Under the axis, one ANNOTATION line: the "direction on file" note. Below that, a 0.35 in secondary strip separated by a 1 px `RULE`: the binary metrics, run together on one line.
- **Panel C, bottom, 4.28 × 2.44 in — the caveat gutter.** A HEAD-size heading, then three rows ~0.62 in tall. Each row: a 0.26 in OPEN badge at the left, then a LABEL-weight caveat name on line 1 and an ANNOTATION-weight one-clause consequence on line 2. Rows separated by 1 px `RULE` hairlines.

Provenance footnote at the BODY's bottom-left, ANNOTATION mono `INK-2`, one line, sitting on the baseline at y = 6.48 in. **No locator inset** — this is a Motivation figure, so the bottom-right 2.60 × 0.52 in block stays empty and nothing else may occupy it.

TAKEAWAY strip from y = 6.65 in, 0.45 in tall, full width: 3 px left rule in `RAMAN-532`, then the takeaway sentence in HEAD weight 600, `INK`.

Reading order: A (the table, left, the whole argument) → B (the number and its controls) → C (why the number is an upper bound).

**Color & style application**

- `PAPER #FFFFFF` canvas, `PANEL #F5F7FA` fill for Panels B and C only (Panel A is unfilled — rules alone), 1 px `RULE #C7CDD6` for every hairline and table rule, `INK #1F2937` for titles/type/axis, `INK-2 #5B6572` for units, ticks, placeholders and the provenance line.
- `RAMAN-532 #17A81A`: the solid 0.42 bar (the one licensed reuse — this quantity is a prediction *from* Raman) and the 3 px takeaway rule. Nothing else in the figure is green.
- `FL1 #2E74D9`: the fluorescence-tile motif for the one measured stain — 0.30 in square, FL1 at 35 % tint, 1 px FL1 border, solid, meaning *acquired*.
- `FL2 #C24BB8`: the three not-yet-acquired stains — same tile geometry at 35 % tint with a 1 px FL2 border, filled with a **vertical hatch** (the deck's fixed "planned / not-built" hatch). Redundantly labelled `NOT ACQUIRED` so hue never carries it alone.
- `NEUTRAL-3 #98A1AC`: the two control bars, drawn as dashed 1 px open stubs with no fill — empty fill is the encoding for "value not on file," so a viewer cannot mistake a placeholder for a measurement.
- `PROBLEM #C0392B`: confined to the three OPEN badges in Panel C (badge geometry = 0.26 in rounded square, `PANEL` fill, 1.5 px `PROBLEM` outline, `PROBLEM` `!`) and to the caveat names. Crimson never appears as a bar, so it is never a same-shape sibling of the green bar — the deuteranopia rule holds.
- `NEUTRAL-3` vertical hatch: the build-status stripe under every CLAIM cell, per the layer-block status convention.
- Motifs reused: **fluorescence tile** (§6.4), **build-status stripe** (§6.11), **OPEN badge** (§6.9). No cell glyphs, no laser spots, no swimlanes.
- Type: Inter throughout; JetBrains Mono at the same pt size for the three literal machine strings (`livedead_ml_experiment.py`, `src/raman/analysis/ml/`, `import preprocess`) and for `F08`.

**Annotations & callouts**

- Title: `Claim versus evidence: real, modest, and not yet a generalization claim`
- Section tag / ID: `MOTIVATION` · `F08`
- Table headers: `CLAIM — designed for` · `EVIDENCE ON FILE`
- Row stubs: `Stains` · `Batches` · `Validation split` · `Where it runs`
- Row 1: `Many — live/dead, proliferation, SA-β-gal, marker antibodies` | `One measured — Live/Dead (Thermo Fixable Blue)`
- Row 2: `Many plates, leave-one-batch-out` | `One session — 2,044 cells · 5,239 points (≈2.6 per cell)`
- Row 3: `Grouped by batch / sample` | `Random StratifiedKFold over cells — 5 folds × 3 repeats, seed 1234`
- Row 4: `Shipped app, ML tab` | `livedead_ml_experiment.py — and it does not currently run`
- Claim-cell stripes (all four): `SPECIFIED, NOT BUILT`
- Tile labels: `ACQUIRED` (FL1 tile) · `NOT ACQUIRED` (FL2 tiles)
- Panel B heading: `Does Raman beat the controls?`
- Bar labels: `Raman → Live/Dead (HistGradientBoosting)` · `Morphology only (cell area, µm²)` · `Permuted labels (negative control)`
- Bar values: `ρ = 0.42` · `95 % CI [PLACEHOLDER — presenter to supply]` · `[PLACEHOLDER — presenter to supply]` (×2)
- Axis title: `Spearman ρ, cell-level pooled out-of-fold (unitless)`
- Under-axis note: `Direction on file: both controls were beaten. Their values are not recorded in the repo.`
- Secondary strip: `Binary (FL > gate): ROC-AUC 0.69 · PR-AUC [PLACEHOLDER — presenter to supply] · ≈7 % positives (n = 2,044 cells, single batch)`
- Panel C heading: `Three known sources of optimism`
- Caveat 1: `Selection optimism` / `Best of nine approaches picked on the same pooled out-of-fold ρ it reports — no outer held-out split.`
- Caveat 2: `No generalization estimate` / `Split is random over cells, not grouped by batch; cells in one sample are correlated.`
- Caveat 3: `Not in the app` / `Baseline lives in experiments/; src/raman/analysis/ml/ does not exist.`
- Provenance footnote: `experiments/livedead_ml_experiment.py · experiments/README.md · REVIEW_FINDINGS.md · REFACTORING_PLAN.md`
- Takeaway: `One stain, one batch, 2,044 cells: Raman predicts the Live/Dead readout at ρ ≈ 0.42 — real signal, modest, and not yet a generalization claim.`

**Deliberately omitted**

- The full nine-model results table — the count "nine" is the point, the ranking is not.
- The null / train-mean and prevalence baselines — a constant predictor has no defined Spearman ρ, so it would need a fourth placeholder for nothing.
- Pearson r and R² columns the script also prints — one primary metric plus one secondary keeps the bar chart at three objects.
- Every preprocessing parameter (despike, crop, arPLS, SG, L2) — irrelevant to whether the number generalizes.
- A colour legend — four categories, all directly labelled in place.

**Data / assets needed**

None of the graphic is schematic; every drawn element is either a verified repo value or an explicit placeholder. The presenter must supply four numbers by re-running `experiments/livedead_ml_experiment.py` against the session `.zip` (the data is not in the repo — code only) and reading its stdout: (1) the morphology-only pooled-OOF Spearman ρ, (2) the permutation-control ρ from the `perm. control` line, (3) the 95 % bootstrap CI printed next to the winning ρ, and (4) the binary PR-AUC. Note the script needs its `import preprocess` at `experiments/livedead_ml_experiment.py:46` repointed at `raman.imaging.preprocess` (or `PYTHONPATH=src` plus a `sys.modules` alias, the workaround `experiments/pointfl_colocalization_experiment.py` already uses) before it will run. If those numbers are not regenerated before the talk, ship the figure with the placeholder strings visible — that is the intended failure mode, not a defect.

**Prompt for a graphics AI**

Draw a flat, vector, 13.333 × 7.5 in slide on white `#FFFFFF`, Inter type, no shadows or gradients. Top-left title in 28 pt: "Claim versus evidence: real, modest, and not yet a generalization claim"; top-right "MOTIVATION" and "F08" in 13 pt grey `#5B6572`. Body splits 7:5. Left: a four-row table with hairline `#C7CDD6` rules only, columns "CLAIM — designed for" and "EVIDENCE ON FILE"; rows Stains, Batches, Validation split, Where it runs; each CLAIM cell has a 4 px vertically-hatched grey `#98A1AC` stripe on its bottom edge labelled "SPECIFIED, NOT BUILT". In the Stains claim cell put four 0.30 in squares — one filled blue `#2E74D9` at 35 % tint, three magenta `#C24BB8` at 35 % tint with vertical hatch. Right top: three horizontal bars on an axis "Spearman ρ, cell-level pooled out-of-fold (unitless)", range −0.10 to 0.50, ticks 0.0/0.2/0.4. Top bar solid green `#17A81A` to 0.42, labelled "ρ = 0.42"; the two below are short dashed grey open stubs ending in "?" labelled "[PLACEHOLDER — presenter to supply]". Right bottom: three caveat rows, each a 0.26 in white square outlined 1.5 px crimson `#C0392B` containing "!", then a crimson caveat name and a grey sub-line. Bottom: a full-width strip with a 3 px green left rule and one 20 pt sentence in `#1F2937`.

---

### G02 — One stain measured: the evidence behind the many-stain claim

**Section:** Motivation/Planning (adjacent to F06/F27/F103) · **Priority:** core · **Type:** evidence-status matrix (6 stain rows × 6 evidence columns) in four cell states, with never-attempted cells drawn as visibly empty dashed boxes and a per-column "n of 6 stains" tally in the header

**Why this figure exists**

F01 states the claim ("predict *many* fluorescent stains from a single cell's Raman spectra… live/dead is one example, not a hardcoded type", `docs/superpowers/specs/2026-07-15-ml-tab-design.md:22`, verified), F06 draws the fan-out from one spectrum to a registry of per-stain models, F56 gives it an architecture (shared trunk, swappable heads, `ml-tab-design.md:86`), and F27 gives the admission procedure for adding stain N+1. Every one of those figures is about *many*. None of them shows how many have actually been run. Stain N+1 has never been run, and the deck currently never says so in a single object a reviewer can audit.

This is the deck's largest unforced vulnerability. One measured stain is, on its face, indistinguishable from a single correlational finding dressed as a platform — and a committee member who works that out *for themselves*, mid-talk, discounts everything upstream of it. Drawn honestly, the same fact is a strength: it converts an unstated weakness into a stated scope, and it makes F27 read as what it is — a plan for admitting the next stain — rather than as a claimed capability. It also pre-empts the two follow-up questions the honest version invites: *"is the blocker the software?"* (no — the app's fluorescence model is already stain-agnostic: an N-plane FL tiff is normalised to a channel stack, per-channel names are de-duplicated onto stable channel ids, and each channel carries its own gate and exclusion policy — `src/raman/imaging/fl_channels.py` `as_channel_stack` / `unique_channel_names`, `src/raman/targeting/targeting_gating.py`; verified) and *"why not just co-stain?"* (the physical answer is in the project's own protocol: **"All stains are blue → one stain per coverslip. You cannot co-stain senescence + Live/Dead on the same cell"** — `docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md:40`, verified). The empty columns are a wet-lab and data gap with a physical cause, not a coding backlog — and that is a far better story than silence.

It sits beside F103 (which answers "what code exists?") and answers the harder sibling question: **what evidence exists?**

**The one takeaway**

*One stain has been carried end to end; five named stains and the entire cross-stain transfer column are still empty — the platform is a designed protocol with one worked instance, not a demonstrated multiplex.*

**What it must show**

A 6 × 6 matrix. All facts below were checked against the repo; anything not in the repo is drawn as the literal `[PLACEHOLDER — presenter to supply]` string.

**The six rows** (the stains this project itself names — four target families from `docs/superpowers/specs/2026-07-19-ml-plan-revision-and-chemical-priors.md:147–148`, "live/dead, SA-β-gal, EdU, p16/p21/γH2AX", plus the two further stains named in the wet-lab protocol at `2026-06-29_pHDF_senescence_H2O2_protocol.md:49`):

1. **Live/dead — Thermo Fixable Blue.** UV-excited, ~350 nm ex / ~450 nm em, deliberately spectrally separate from the 532 nm Raman excitation (`ml-tab-design.md` §10.1; notebook 2026-07-05 region, lines 9652 / 10107). The worked example.
2. **Nuclear counterstain — DAPI / Hoechst.** Real imaged data exists: `fl_dapi_name: "A1_-1_2_1_DAPI_001.tif"` in the registration session folder `260526_092800_A1 20X PL FL` (`configs/config.yaml:84–87`, verified), at `fl_um_per_px: 0.353` (`configs/config.yaml:95`). Named "DAPI" by decision, source tiffs are `*_DAPI_*.tif`, to be flipped to "Hoechst" only on user confirmation (`docs/planning/feedback_punchlist.md:27, 116`).
3. **Senescence — fluorogenic SA-β-gal.** The one stain with a complete written plate design.
4. **MitoView Blue.** Named in the same protocol, explicitly deferred: "Only Senescence + Live/Dead are used on Plate 1; Hoechst/MitoView are held for a later plate" (`protocol:49`), and "the second plate is also where … Hoechst/MitoView can be added if you want them later" (`protocol:185`).
5. **Proliferation — EdU.** Named target only.
6. **Marker antibodies — p16 / p21 / γH2AX.** Named target only.

**The six columns**, left to right, in the order a stain must actually pass through: `Plate designed` · `Cells stained` · `FL imaged` · `Raman acquired` · `Model trained` · `Cross-stain transfer shown`.

**Four cell states, each redundantly encoded** (fill state + a word, never hue alone):

- **DONE** — solid `INK` fill, white `✓`, no border. The column is discharged for this stain.
- **PARTIAL** — `NEUTRAL-2` fill, 1 px `RULE` border, the ANNOTATION word `PARTIAL`. Defined precisely: *something exists in this column, but it does not discharge the column for the data actually in hand.* Every PARTIAL cell's qualification is named in that row's annotation line — no unexplained halves.
- **PLANNED** — vertical-hatched `NEUTRAL-3` on `PANEL`, 1 px `RULE` border, the ANNOTATION word `PLANNED`. Vertical hatch is the system's fixed "planned / not-built" angle (§3).
- **EMPTY** — the `BLANK` token: no fill, 1.5 px `INK-2` dashed (4,3) outline, nothing inside. Emptiness is the encoding (§2.2). This is the figure's whole point and it must not be softened with a grey tint, an "N/A", a dash, or a hatch.

**The exact 36-cell state map** (this is the figure's content; draw it exactly):

| Stain | Plate designed | Cells stained | FL imaged | Raman acquired | Model trained | Cross-stain transfer |
|---|---|---|---|---|---|---|
| Live/dead — Fixable Blue | **PARTIAL** | **DONE** | **DONE** | **DONE** | **DONE** | *empty* |
| Nuclear counterstain — DAPI/Hoechst | *empty* | **DONE** | **DONE** | **PARTIAL** | *empty* | *empty* |
| Senescence — SA-β-gal | **DONE** | *empty* | *empty* | *empty* | *empty* | *empty* |
| MitoView Blue | **PLANNED** | *empty* | *empty* | *empty* | *empty* | *empty* |
| Proliferation — EdU | *empty* | *empty* | *empty* | *empty* | *empty* | *empty* |
| Markers — p16 / p21 / γH2AX | *empty* | *empty* | *empty* | *empty* | *empty* | *empty* |

Totals: **7 done · 2 partial · 1 planned · 26 empty, of 36 cells.** Draw the tally; it is checkable against the graphic.

**Why each non-empty cell is what it is** (all verified):

- **Live/dead · Plate designed = PARTIAL.** A live/dead plate *is* designed — the 2026-06-29 protocol puts Live/Dead coverslips in columns 3/6 against paired **Unstained** coverslips in columns 1/4 (`protocol:19–27`) — but the measured coverslip predates that design and satisfies neither arm: the notebook records "LIVE/DEAD Fixable Blue on a mostly-live pHDF culture, with modest live-vs-background contrast (~1.2×) and **no dead-cell control**", and states plainly that flat-field and log scaling "do **not** manufacture a clean live/dead split that the data doesn't contain" (`RESEARCH_NOTEBOOK.md:10860–10872`). This is exactly F27's gate 1 firing on the project's own worked example; the corroborating code fact is that `grep -rn "unstained" src/` returns **zero hits** (verified this session).
- **Live/dead · Cells stained / FL imaged / Raman acquired = DONE.** The measured session is a real acquisition: `Save_Session_21`, well `HDF7_2D_26`, **2,051 cells in six focal bands** (`RESEARCH_NOTEBOOK.md:1843`); the per-point experiment's inventory of a 1.6 GB session reports **2,044 cells, 5,239 measured points** (`RESEARCH_NOTEBOOK.md:4176`), ≈ 2.56 points per cell, with 737 of 2,051 measured cells carrying only a single point (`:4233`). 532 nm, 5 accumulations × 1 s (`STATUS.md:77`). FL is a same-FOV plane on the (13294, 14375) mosaic grid, so no registration warp is needed (`RESEARCH_NOTEBOOK.md` per-point entry).
- **Live/dead · Model trained = DONE, with its qualifiers on the row.** "Raman→live/dead is *real but modest* (continuous ρ≈0.42, binary AUC≈0.69), single-batch, random k-fold (not grouped)" (`ml-tab-design.md:24`, verified); the trained set is "N≈1600, single batch" (`ml-tab-design.md:181`, verified); the winner was chosen by argmax over nine approaches on the same pooled out-of-fold metric it reports, with no outer held-out split, so ρ ≈ 0.42 is **optimistically biased** and is an upper bound (`docs/planning/REVIEW_FINDINGS.md:174`, verified). Class balance ≈ 7 % positive, which is why the continuous score is the sound target (`experiments/livedead_ml_experiment.py` docstring, verified). In the spec's own trust vocabulary this is **within-batch-only** (`ml-tab-design.md` §11).
- **Nuclear counterstain · Cells stained / FL imaged = DONE.** The DAPI plane exists and is used (`configs/config.yaml:84–87`, plus the DAPI segmentation block at `:97–108`).
- **Nuclear counterstain · Raman acquired = PARTIAL.** Raman *was* acquired on that field — but as an **82 × 82 area-scan raster over 300 × 300 µm** on Huh7, 5 accumulations × 1 s, ~11 h, 20×/0.5, 1024 spectral channels (`configs/config.yaml:16–24, :31`), i.e. a map, not the per-cell targeted point list the platform trains on. Different modality, and DAPI was consumed for nuclei segmentation and BF↔FL registration (`configs/config.yaml` `registration` block), never as a prediction target — hence **Model trained = empty** on this row.
- **Senescence · Plate designed = DONE.** One 24-well plate, rows = H₂O₂ dose (0 / 50 / 100 / 200 µM), left half harvested Day 3 and right half Day 5, and within each half col 1/4 = **Unstained**, col 2/5 = **Senescence**, col 3/6 = **Live/Dead** — one coverslip per (dose × stain × day), 24 total (`protocol:19–27`, verified). It carries the paired unstained arm F27's gate 1 demands, a written class definition, a "split train/test by **coverslip / biological replicate**, never by random cell" rule (`protocol:174`), a confounder list including cell density, and a required second biological replicate as the held-out test set (`protocol:176–185`). One open item: the reagent itself is still `[FILL IN: which — e.g. SA-β-gal fluorogenic]` (`protocol:49`).
- **MitoView Blue · Plate designed = PLANNED.** Named and explicitly deferred to a later plate (`protocol:49, :185`).
- **The entire Cross-stain transfer column = empty.** Nothing in the repo demonstrates a model or trunk carrying from one stain to another. The multi-task shared-trunk model is listed under "**Unlocked by data growth**, designed-in now" (`ml-tab-design.md:30`) and as step 6 of the build order (`:286`); the trunk is designed so heads can later be tied together ("the **encoder/trunk stays identical**", `:86`). The nearest thing to a written transfer test is the protocol's stained→unstained check — the Unstained coverslips "let you test whether a classifier trained on stained data transfers to unstained" (`protocol:173`) — which is a *stain-artifact* control, not cross-stain transfer, and has not been run.

**One further honest line the figure must carry:** the blocker is not the software. The FL data model already takes an arbitrary N-channel tiff and gives every channel a stable id, a unique display name, its own gate, and its own exclusion policy (`fl_channels.py`, `targeting_gating.py`, `targeting_session.py`; verified). What has never happened is a second stain's worth of *cells*.

**Layout**

Canvas 13.333 × 7.5 in. TITLE band 0.45–1.20 in, title left-aligned at the 0.55 in margin; `G02` in ANNOTATION mono at the top-right above the right-aligned section tag. **No locator inset** (Motivation / Planning section, §5): the 2.60 × 0.52 in rectangle at x 10.18 → 12.78 in, y 6.03 → 6.55 in **stays empty and nothing may enter it** — the matrix therefore ends at y = 6.00 in.

Single panel, no panel box, no border. Two horizontal blocks:

- **Row-label block, x 0.55 → 5.05 in (4.50 in wide).** Each row: a 0.30 in fluorescence-tile square at x 0.55, then from x 0.95 the stain name at LABEL 16 pt `INK` on line 1, and beneath it one to four ANNOTATION 13 pt `INK-2` evidence lines. Text must not exceed 62 characters per line at this width.
- **Matrix block, x 5.25 → 12.78 in (7.53 in).** Six columns at a 1.255 in pitch; each cell is a **1.05 × 0.40 in** rectangle centred in its pitch (0.205 in of clear space between cells). Cells are geometrically identical in all four states — only fill, border and the single glyph/word change.

**Vertical schedule:**

- **Column-header band, y 1.30 → 2.10 in.** Above the row-label block: `Stain` at LABEL, then two ANNOTATION lines. Above each matrix column: the column name at LABEL over two lines, then the tally at ANNOTATION. A 1 px `RULE` hairline runs the full live width at y = 2.14 in, closing the header.
- **Row 1 (live/dead), y 2.18 → 3.24 in (1.06 in pitch).** The only row with four annotation lines. Its full-width band (x 0.55 → 12.78) is filled `PANEL` `#F5F7FA` with **no border** — a value change only, marking the one row that carries evidence.
- **Rows 2–6, y 3.24 → 6.00 in, 0.552 in pitch each.** One annotation line per row. No row fills, no zebra striping, no gridlines between rows: the dashed empty cells already supply all the structure the eye needs.
- **Provenance line, y ≈ 6.10 in, x 0.55 → 9.90 in**, single ANNOTATION line, `INK-2`. Ends well clear of the reserved empty locator rectangle.
- **TAKEAWAY strip** from y 6.65 in, height 0.45 in: 3 px left rule then the sentence at HEAD weight 600.

**Object budget.** This is a **table-graphic**, the licensed escape from the nine-object limit (§1 principle 2): the matrix reads as one object, plus the header band, plus the row-label block, plus the provenance line — four. There are no axes, no legend, no callout boxes, no arrows.

**Reading order.** Strictly left-to-right along the row a viewer cares about, top-to-bottom down the column they distrust. The design is deliberately scannable in both directions: row 1 is dense and dark, rows 3–6 are almost entirely dashed outline, and column 6 is dashed outline top to bottom.

**Color & style application**

- **Base.** `PAPER` `#FFFFFF`; the single row-1 band in `PANEL` `#F5F7FA`; the header hairline in `RULE` `#C7CDD6`; type in `INK` `#1F2937` (names, headers, title, takeaway) and `INK-2` `#5B6572` (all annotation, tallies, provenance).
- **DONE cells** — solid `INK` `#1F2937`, white `✓` at LABEL size, no border. This is the `MEASURED` semantic from §2.3 (ground truth exists), not a system-register hue: actor colours may not fill a data mark (§2.4) and a matrix cell is a data mark.
- **PARTIAL cells** — `NEUTRAL-2` `#BFC6CF` fill, 1 px `RULE` border, the ANNOTATION word `PARTIAL` centred in `INK`.
- **PLANNED cells** — vertical-hatched `NEUTRAL-3` `#98A1AC` over `PANEL`, 1 px `RULE` border, the ANNOTATION word `PLANNED` centred in `INK`. Vertical is the fixed planned/not-built hatch angle; no other hatch appears in this figure (no 45°, no −45°).
- **EMPTY cells** — `BLANK` exactly as specified: **no fill**, 1.5 px `#5B6572` dashed (4,3) outline, nothing inside. All 26 identical.
- **Fluorescence-tile motif (§6.4), 0.30 in square, row identity only.** Row 1: `FL1` `#2E74D9` at 35 % tint with a 1 px `FL1` border — the honest emission colour of the UV-excited Fixable Blue readout. Row 2: `FL2` `#C24BB8` at 35 % tint with a 1 px `FL2` border — a second/other stain readout, which is precisely what DAPI is here. Rows 3–6: `BLANK` — no fill, 1.5 px `INK-2` dashed outline, because no fluorescence channel has ever existed for them. **Grayscale audit note:** FL1 (L* ≈ 50) and FL2 (L* ≈ 55) sit closer than the 25 L* separation §3 requires of same-shape fills. They are permitted here because they are *identity markers carrying a direct text label 0.10 in to their right*, not data marks that are ever compared to one another — the state information lives entirely in the matrix cells. If the deck's audit prefers strictness, drop row 2's tile to `BLANK` as well and leave exactly one filled tile in the figure; the takeaway is unchanged and the picture gets stronger.
- **Reserved hues deliberately absent.** No `RAMAN-532` green (nothing here is a spectrum, a point or a prediction), no `CELL-EDGE`, no `NUCLEUS`, no `SIG`/`NS`/`EQUIV` (no test is being reported), no `PROBLEM` crimson and no `FIX` teal (this figure indicts nothing and fixes nothing — it is a ledger, and drawing the empty column in crimson would turn an honest scope statement into a self-accusation). `SOFTWARE`/`HUMAN`/`INSTRUMENT` are absent because no actor lane is drawn.
- **Emphasis, used exactly once.** The tally under column 6 — `0 of 6 stains` — is set at weight 500; every other tally is weight 400. §4 licenses weight 500 for "the one number a figure is about".
- **Flat only.** No shadows, no gradients, no rounded cards, no 3D, no icons. The `PANEL` band behind row 1 is a value change, not elevation.
- **Takeaway strip left rule:** 3 px `FL2` `#C24BB8` — the dominant semantic of the figure is *the other stains*, five of the six rows.
- **Dark variant:** `PAPER` → `#12161B`, `PANEL` → `#1B2129`, `RULE` → `#39414B`, `INK` → `#EDEFF2`, `INK-2` → `#A6AEB8`, `NEUTRAL-2` → `#454E59`, `NEUTRAL-3` → `#6E7883`, `FL1` → `#5B9BF5`, `FL2` → `#E07BD8`. DONE cells become solid `#EDEFF2` with a `#12161B` `✓` (fill and glyph swap together so "solid = done" survives). Hatch angle, dash pattern, geometry and layout identical.

**Annotations & callouts**

- **Title (TITLE, 28 pt, `INK`):** `One stain measured: the evidence behind the many-stain claim`
- **Section tag (ANNOTATION caps, `INK-2`, right margin):** `MOTIVATION` — change to `PLANNING` if the deck seats this next to F103 rather than after F06. **Figure ID above it, ANNOTATION mono:** `G02`
- **Row-label header (x 0.55):** `Stain` (LABEL); then two ANNOTATION lines — `six named in the specs and the wet-lab protocol` / `the app's FL channel model is already stain-agnostic`
- **Column headers (LABEL over two lines, then the ANNOTATION tally):**
  - `Plate` / `designed` — `1 of 6 stains`
  - `Cells` / `stained` — `2 of 6 stains`
  - `FL` / `imaged` — `2 of 6 stains`
  - `Raman` / `acquired` — `1 of 6 stains`
  - `Model` / `trained` — `1 of 6 stains`
  - `Cross-stain` / `transfer shown` — `0 of 6 stains` (weight 500), and on a third ANNOTATION line beneath it: `never attempted`
  - Tallies count **fully-filled cells only**; PARTIAL and PLANNED are excluded, which is why `Raman acquired` reads 1 and not 2.
- **Row 1 — `Live/dead — Thermo Fixable Blue`** (LABEL), then four ANNOTATION lines:
  - `n = 2,051 cells · n = 5,239 Raman points · one well`
  - `Spearman ρ = 0.42 (unitless) · ROC-AUC = 0.69 (unitless)`
  - `N ≈ 1,600 cells trained · random k-fold · within-batch only`
  - `measured before the plate design — no unstained or dead control`
- **Row 2 — `Nuclear counterstain — DAPI / Hoechst`:** `Huh7 area scan, 82 × 82 grid over 300 × 300 µm — not per-cell`
- **Row 3 — `Senescence — fluorogenic SA-β-gal`:** `24-well, dose × day, paired unstained arm; reagent still open`
- **Row 4 — `MitoView Blue`:** `named in the same protocol — deferred to a later plate`
- **Row 5 — `Proliferation — EdU`:** `named target only — no plate, no cells, no image`
- **Row 6 — `Marker antibodies — p16 / p21 / γH2AX`:** `named target only — no plate, no cells, no image`
- **Provenance line (ANNOTATION, `INK-2`, bottom-left):** `Cell states: 7 done · 2 partial · 1 planned · 26 empty, of 36 cells · one stain per coverslip — every stain in hand is blue`
- **Takeaway strip (HEAD, weight 600, `INK`):** `One stain is carried end to end; five named stains and the whole transfer column are still empty — a designed protocol with one worked instance.`

**Deliberately omitted**

- **Any invented row.** Only stains this project has itself named in a spec or the wet-lab protocol appear. No "e.g. lipid droplets", no aspirational panel of ten.
- **A time axis / roadmap dates.** This is a state ledger, not a schedule; dates inside the graphic are banned (§7) and a projected fill date is a promise the repo does not make. F103 and the planning figures own the sequencing.
- **The four reject gates.** They are F27's whole subject; repeating them here would make two figures with one takeaway. The single gate-1 consequence that belongs here is on row 1's fourth annotation line.
- **The trunk/heads architecture.** F56 owns it. The transfer column's emptiness is the fact; the mechanism that would fill it is elsewhere.
- **Optimism-bias arithmetic, PR-AUC, bootstrap CIs, the permutation and morphology-only controls.** Row 1's three numbers plus `within-batch only` are the qualification budget for a ledger; the full honest-evaluation apparatus is its own figure.
- **`PROBLEM` badges and struck-out arrows.** Nothing here is a defect. An unrun experiment is not a bug, and drawing it in crimson would overclaim in the other direction.
- **The per-point FL co-localization result (Δ = +0.216 local vs global).** It sharpens the *label* for the one measured stain; it does not add a stain.
- **A colour key.** Four cell states, each already carrying a word or a `✓`; a key would restate what the cells say (§7).
- **Cell counts for empty rows.** They are zero; a drawn zero would compete with the drawn emptiness.

**Data / assets needed**

Fully schematic — no plots, no micrographs, no raster content. Every string is quoted from a file already in the repo. Verification anchors, in the order they appear:

- Row/target list: `docs/superpowers/specs/2026-07-19-ml-plan-revision-and-chemical-priors.md:147–148`; `docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md:49`
- Platform claim + baseline + trained N + trust vocabulary + transfer status: `docs/superpowers/specs/2026-07-15-ml-tab-design.md:22, :24, :30, :86, :181, :187, :286`
- Optimism bias of ρ ≈ 0.42: `docs/planning/REVIEW_FINDINGS.md:174`; class balance and controls: `experiments/livedead_ml_experiment.py` module docstring
- Measured live/dead session: `RESEARCH_NOTEBOOK.md:1843` (`Save_Session_21`, well `HDF7_2D_26`, 2,051 cells, six focal bands), `:4176` (2,044 cells / 5,239 points), `:4233` (737/2,051 single-point cells), `:10860–10872` (no dead-cell control, ~1.2× contrast); `STATUS.md:77` (532 nm, 5 acc × 1 s)
- DAPI/Hoechst evidence: `configs/config.yaml:16–24, :31, :84–87, :95, :97–108`; `docs/planning/feedback_punchlist.md:27, :116`
- Senescence plate design: `docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md:19–27, :40, :49, :173, :174, :176–185`
- Stain-agnostic FL model: `src/raman/imaging/fl_channels.py` (`as_channel_stack`, `unique_channel_names`), `src/raman/targeting/targeting_gating.py`, `src/raman/targeting/targeting_session.py`
- Negative controls verified this session: `grep -rn "unstained" src/` → 0 hits; `src/raman/analysis/ml/` → does not exist; `grep -n -i "senescen" RESEARCH_NOTEBOOK.md` → 2 hits, neither a data entry (so no senescence acquisition has been logged)

**Three things the presenter must supply or reconcile before this figure is final:**

1. **Which session produced ρ ≈ 0.42.** `experiments/livedead_ml_experiment.py` reads "a saved session `.zip`" and the repo never names the file. The named real session in the notebook is `Save_Session_21` (2,051 cells) and the per-point inventory reports 2,044 cells / 5,239 points on a 1.6 GB session, while the spec quotes the trained set as N ≈ 1,600. Confirm the file and the reconciliation of 2,051 / 2,044 / ≈1,600 — do **not** merge them into one number on the graphic: `[PLACEHOLDER — presenter to supply]`.
2. **The senescence reagent.** Still `[FILL IN: which — e.g. SA-β-gal fluorogenic]` in the protocol; if it has since been chosen, name it on row 3, otherwise the row label keeps `reagent still open`: `[PLACEHOLDER — presenter to supply]`.
3. **Whether any second-stain cells have been stained or imaged since 2026-07-21.** If so, the affected cells flip and the header tallies must be recomputed — the tallies are the figure's audit trail and must always match the drawn cells: `[PLACEHOLDER — presenter to supply]`.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide on white `#FFFFFF`, Inter type throughout, no shadows, no gradients, no rounded cards, no icons. Top-left title at 28 pt `#1F2937`: "One stain measured: the evidence behind the many-stain claim". Top-right at 13 pt `#5B6572`: "G02" above "MOTIVATION". Leave the rectangle x 10.18–12.78 in, y 6.03–6.55 in completely empty.

Body is a 6-row × 6-column status matrix. Left block x 0.55–5.05 in holds the row labels; matrix block x 5.25–12.78 in holds six columns at a 1.255 in pitch, each cell a 1.05 × 0.40 in rectangle centred in its pitch.

Header band y 1.30–2.10 in, closed by a 1 px `#C7CDD6` rule at y 2.14 in. Above the left block: "Stain" at 16 pt, then 13 pt `#5B6572` lines "six named in the specs and the wet-lab protocol" and "the app's FL channel model is already stain-agnostic". Above each column, 16 pt over two lines then a 13 pt `#5B6572` tally: "Plate / designed — 1 of 6 stains", "Cells / stained — 2 of 6 stains", "FL / imaged — 2 of 6 stains", "Raman / acquired — 1 of 6 stains", "Model / trained — 1 of 6 stains", "Cross-stain / transfer shown — 0 of 6 stains" (this last tally at medium weight) with a third line "never attempted".

Rows top to bottom. Row 1 spans y 2.18–3.24 in and sits on a full-width `#F5F7FA` band with no border; rows 2–6 are 0.552 in tall each, ending at y 6.00 in. Row labels at 16 pt `#1F2937` with 13 pt `#5B6572` lines beneath:
Row 1 "Live/dead — Thermo Fixable Blue" + "n = 2,051 cells · n = 5,239 Raman points · one well" + "Spearman ρ = 0.42 (unitless) · ROC-AUC = 0.69 (unitless)" + "N ≈ 1,600 cells trained · random k-fold · within-batch only" + "measured before the plate design — no unstained or dead control".
Row 2 "Nuclear counterstain — DAPI / Hoechst" + "Huh7 area scan, 82 × 82 grid over 300 × 300 µm — not per-cell".
Row 3 "Senescence — fluorogenic SA-β-gal" + "24-well, dose × day, paired unstained arm; reagent still open".
Row 4 "MitoView Blue" + "named in the same protocol — deferred to a later plate".
Row 5 "Proliferation — EdU" + "named target only — no plate, no cells, no image".
Row 6 "Marker antibodies — p16 / p21 / γH2AX" + "named target only — no plate, no cells, no image".

At the far left of rows 1 and 2, a 0.30 in square: row 1 filled `#2E74D9` at 35 % tint with a 1 px `#2E74D9` border; row 2 filled `#C24BB8` at 35 % tint with a 1 px `#C24BB8` border. Rows 3–6 get the same square with **no fill** and a 1.5 px dashed `#5B6572` outline.

Fill the 36 cells exactly: row 1 = PARTIAL, DONE, DONE, DONE, DONE, EMPTY; row 2 = EMPTY, DONE, DONE, PARTIAL, EMPTY, EMPTY; row 3 = DONE, then five EMPTY; row 4 = PLANNED, then five EMPTY; rows 5 and 6 = six EMPTY each. DONE = solid `#1F2937` rectangle with a white check mark, no border. PARTIAL = `#BFC6CF` fill, 1 px `#C7CDD6` border, the word "PARTIAL" at 13 pt `#1F2937`. PLANNED = vertical hatching in `#98A1AC` over `#F5F7FA`, 1 px `#C7CDD6` border, the word "PLANNED" at 13 pt. EMPTY = no fill at all, 1.5 px dashed `#5B6572` outline, nothing inside. Do not tint, shade, cross out or annotate the empty cells — their emptiness is the message, and the entire right-hand column is empty.

At y 6.10 in, x 0.55–9.90 in, one 13 pt `#5B6572` line: "Cell states: 7 done · 2 partial · 1 planned · 26 empty, of 36 cells · one stain per coverslip — every stain in hand is blue".

Bottom strip from y 6.65 in: a 3 px `#C24BB8` left rule, then at 20 pt semibold `#1F2937`: "One stain is carried end to end; five named stains and the whole transfer column are still empty — a designed protocol with one worked instance."

---

### G12 — A virtual stain must arrive with an interval and the right to refuse

**Section:** ML / Motivation · **Priority:** core · **Type:** Two-panel field comparison + per-cell ledger — a **labelled target-state mock** drawn over a real app capture

**Why this figure exists**

Every one of the 113 catalogued figures explains a mechanism; none shows the thing the mechanism is for. The platform's product is a field of unstained cells carrying a predicted stain score, and the deck currently asks the audience to imagine it. This figure renders it once, at the size of a result, and simultaneously makes it impossible to mistake for one: the measured half is a real capture from the shipped app, the predicted half is explicitly stamped `SCHEMATIC — NOT MEASURED` and `SPECIFIED, NOT BUILT`. It rescues the ML section's abstract "virtual multiplex vector" language (`docs/superpowers/specs/2026-07-15-ml-tab-design.md` §11) by giving it a picture, and it pre-empts the reviewer question that follows every virtual-staining talk — *what happens to a cell the model has never seen?* — by putting the refusal on screen rather than in a caveat.

**The one takeaway**

*The product is not a pretty picture — it is a per-cell interval plus the right to refuse; this render is the display contract, not a result.*

**What it must show**

- **The same field twice.** Panel A: the real brightfield field with each segmented cell filled by its **measured** Live/Dead FL readout. Panel B: the identical field with each cell filled by a **predicted** score in the same units, on the same colour scale. The measured readout is `mean intensity inside the cell outline`, computed by `compute_cell_readouts()` in `src/raman/imaging/fl_channels.py:86`.
- **One shared colourbar**, viridis, labelled `Live/Dead FL intensity (mean camera counts in outline, flat-field corrected)`. Min/max ticks: **read them from the real capture** — `compute_readouts_fingerprint.json` written by the `compute_readouts` capture scenario carries `min`, `max`, `mean`, `n_cells`, `n_readouts`, `n_nan`. Until that file is generated: `[PLACEHOLDER — presenter to supply]` at both ends.
- **Nine cells, all of them shown, none cherry-picked.** Use the real integer `id` values from the session's `mosaic_cells` records — not invented labels. Number of cells drawn: 9 (a countable crop, per design principle 2).
- **One abstaining cell**, drawn in panel B with **no score at all**: `EXCLUDED` hatch + `✕`, plus the words `ABSTAINED — outside the model's applicability domain`. Contract source: ML spec §11, "an applicability-domain / novelty check that *abstains* on out-of-distribution cells … rather than confidently mis-staining them."
- **A per-cell conformal interval** for each of the nine cells in the panel-C ledger: predicted point estimate as an open dashed marker with a vertical interval bar. Coverage level is **not** specified anywhere in the repo → write it as `coverage [PLACEHOLDER — presenter to supply]`.
- **The trust badge, at its true current value: `EXPERIMENTAL`.** The spec's three states are *validated cross-batch / within-batch-only / experimental* (ML spec §11). The program plan's split choke-point "refuses a 'generalization' label when `n_batches==1`" (`docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md`, Task 0.9) — so on today's single batch the badge cannot be anything else.
- **The honest baseline chip**, so no viewer reads the mock as performance: `Spearman ρ ≈ 0.42 continuous, ROC-AUC ≈ 0.69 binary; n ≈ 1600 cells, single batch, random k-fold (not grouped)` — quoted from `docs/superpowers/specs/2026-07-15-ml-tab-design.md` §1 and §10. These are the *only* real numbers on the figure, and they describe the reference experiment, **not** this render.
- **Every value inside panels B and C is `[PLACEHOLDER — presenter to supply]`** and drawn as illustration. No predicted number, no interval width, no novelty score may be a plausible-looking figure.

**Layout**

Standard 13.333 × 7.5 in frame. TITLE band top-left; `G12` in ANNOTATION mono top-right above the section tag `ML`.

Body 1.30 → 6.55 in, split **5 + 5 + 2 columns**.

- **Top row, y 1.30 → 4.35 in (3.05 in tall).**
  - **Panel A**, columns 1–5 (≈4.85 in wide): the real BF micrograph crop, greyscale, 1 px `RULE` border. Nine cell outlines, 2 px `CELL-EDGE`. Each cell's interior filled at ~70 % opacity with its measured value through viridis. A 3 px **solid** `INK` rule along the panel's top edge. Panel letter `A` at HEAD weight, outside the box, top-left, offset 0.10 in left / 0.02 in up.
  - **Panel B**, columns 6–10 (≈4.85 in wide): pixel-identical crop, identical outlines, identical geometry — the *only* differences are the fill values and the abstained cell. A 3 px **dashed (4,3)** `RAMAN-532` rule along the top edge. A 4 px vertical-hatched `NEUTRAL-3` BUILD-STATUS stripe along the bottom edge, `SPECIFIED, NOT BUILT` in ANNOTATION caps at its bottom-right.
  - **Right column**, columns 11–12 (≈1.86 in): a vertical viridis colourbar 0.30 × 2.00 in with min/max ticks and its unit label set vertically; beneath it the trust badge chip; beneath that the honest-baseline chip in ANNOTATION.
- **Panel C ledger, y 4.61 → 5.95 in (1.34 in tall), full 12-column width.** A single small plot, spines left and bottom only, no gridlines.
  - **x:** categorical, nine ticks, the real cell ids, axis title `Cell id (n = 9 cells)`.
  - **y:** `Live/Dead FL (mean counts in outline)`, **same range and same units as the colourbar**, 4 ticks maximum, both limits `[PLACEHOLDER — presenter to supply]` until read from `compute_readouts_fingerprint.json`.
  - Per cell id: one **filled `INK` circle** at the measured value (real), one **open dashed `RAMAN-532` ring** at the predicted value (mock), and a 2 px `RAMAN-532` vertical interval bar with 1 px caps through the ring. At the abstained id: the measured dot is present; in place of ring and bar sits a narrow `EXCLUDED`-hatched box with `✕`, captioned `ABSTAINED`.
  - `SCHEMATIC — NOT MEASURED` in ANNOTATION `INK-2` inside the plot area, upper-left; 4 px vertical-hatched `NEUTRAL-3` stripe along the panel's bottom edge.
- **LOCATOR INSET**, bottom-right, 2.60 × 0.52 in, its bottom edge 0.10 in above the takeaway strip: 18-segment rail, last two segments filled `SOFTWARE`, caption `S17–S18 · MODEL`. (Match the exact stage numbers to F19's rail before export.)
- **TAKEAWAY strip** from y = 6.65 in, 3 px left rule in `RAMAN-532`.

**Color & style application**

- `BF` `#E9EBEE` / stroke `#8C9196` — the brightfield raster and its border in both panels.
- `CELL-EDGE` `#E8B10A`, 2 px closed outline — every cell boundary, both panels, identical. Never a fill.
- **viridis** — the one continuous ramp, carrying the per-cell scalar in A, B and the C axis. This is the app's existing convention for a per-cell scalar false-colour (`src/raman/app/explore_window.py:666 _redraw_bf_fills`, heat branch, `_get_cmap` at :158).
- `MEASURED` `INK` `#1F2937` — panel A's solid top rule and every filled measured circle in C.
- `PREDICTED` = `RAMAN-532` `#17A81A`, **always dashed, always open marker** — panel B's top rule, the C rings, the C interval bars. This is the design system's single licensed reuse of the reserved green: the prediction comes *from* Raman.
- `EXCLUDED` `#98A1AC` + 45° hatch + `✕` — the abstaining cell in B and its column stub in C. Abstention is a refusal to emit a row, so it uses the deck's existing dropped-row encoding rather than a new one.
- `PROBLEM` `#C0392B` **as an outline only** — the `EXPERIMENTAL` trust badge is drawn as the §6.9 `OPEN` badge: `PANEL` fill, 1.5 px `PROBLEM` outline, word in `PROBLEM` LABEL caps. Green and crimson co-occur on this canvas, so the crimson object is confined to a badge and is never a same-shape sibling of a green mark (§3).
- `NEUTRAL-3` `#98A1AC` vertical hatch — BUILD-STATUS stripe on B and C = SPECIFIED, NOT BUILT.
- `INK-2` `#5B6572` — every caveat line, `SCHEMATIC — NOT MEASURED`, units, and the locator caption.
- Motifs reused: cell glyph (here the real segmented outline), the fluorescence-tile motif is **not** used (real imagery replaces it), BUILD-STATUS stripe, `OPEN`-variant badge, locator inset.
- Redundant encoding audit: measured vs predicted is carried by **panel position + fill state + line style + direct label**, never by hue alone. Grayscale-safe: filled `INK` disk vs open dashed ring differ by fill state; amber closed outlines vs green open rings differ by shape.

**Annotations & callouts**

- Title: `A virtual stain must arrive with an interval and the right to refuse`
- Section tag: `ML` · Figure id: `G12`
- Panel A heading: `A · Measured stain — Live/Dead (Fixable Blue, UV-excited)`
- Panel A footer, ANNOTATION caps `INK-2`: `MEASURED — REAL CAPTURE FROM THE APP`
- Panel B heading: `B · Predicted stain — from the 532 nm Raman spectrum alone`
- Panel B in-plot, ANNOTATION `INK-2`: `SCHEMATIC — NOT MEASURED. Values illustrate the display contract, not model output.`
- Panel B stripe caption, ANNOTATION caps: `SPECIFIED, NOT BUILT`
- Abstain callout (leader line to the hatched cell): `ABSTAINED — outside the model's applicability domain; no score is shown` / second line, ANNOTATION: `Novelty score [PLACEHOLDER — presenter to supply] > threshold [PLACEHOLDER — presenter to supply]`
- Colourbar label: `Live/Dead FL intensity (mean camera counts in outline, flat-field corrected)`; ticks `[PLACEHOLDER — presenter to supply]` … `[PLACEHOLDER — presenter to supply]`; beneath, ANNOTATION: `One scale for A and B — a prediction is in the units of the readout it replaces.`
- Trust badge chip: `TRUST BADGE: EXPERIMENTAL` / beneath, ANNOTATION: `Not "validated cross-batch". One batch cannot certify generalization, so the split choke-point refuses that label.`
- Honest-baseline chip, ANNOTATION `INK-2` (path in mono): `Committed baseline — not this render: Spearman ρ ≈ 0.42 (continuous), ROC-AUC ≈ 0.69 (binary); n ≈ 1600 cells, single batch, random k-fold (not grouped). docs/superpowers/specs/2026-07-15-ml-tab-design.md`
- Panel C heading: `C · Per cell: measured value, predicted value, and the conformal interval (coverage [PLACEHOLDER — presenter to supply])`
- Panel C in-place labels on the first cell only: `Measured` · `Predicted` · `Conformal interval`
- Panel C axis titles: `Cell id (n = 9 cells)` · `Live/Dead FL (mean counts in outline)`
- Locator caption: `S17–S18 · MODEL`
- Takeaway: `The product is not a pretty picture — it is a per-cell interval plus the right to refuse; this render is the display contract, not a result.`

**Deliberately omitted**

- Any accuracy statistic printed on the render — it would invite reading a mock as a measurement.
- A predicted-vs-measured scatter or regression line — that is a different figure, and here every point would be fabricated.
- A signed difference map (A − B) — a residual map of invented numbers is the most misleading object this figure could contain.
- Model architecture, feature sets, HPO, LOBO folds — they belong in the ML-method figures; here they are noise.
- napari window chrome, menus, the tab strip, the colormap dropdown — §7 forbids UI pixels unless the figure is about the panel.

**Data / assets needed**

**This figure cannot be produced from the app today.** The ML tab is *designed, not built*: `docs/superpowers/specs/2026-07-15-ml-tab-design.md` carries `Status: Design (polished, not yet planned or implemented)` and states in §1 that "there is **no supervised ML in the shipped app** — `src/` has only unsupervised viz (PCA, UMAP/t-SNE, KMeans/HDBSCAN)". There is no predicted-score column, no conformal interval, no applicability-domain check and no trust badge in the codebase. **Panels B and C are therefore a target-state mock and must carry the `SCHEMATIC — NOT MEASURED` text and the `SPECIFIED, NOT BUILT` stripe in the exported file.** Panel A is real and must be genuinely captured — do not mock it.

*Note: the repo backs up source code only; no session data is tracked. The presenter supplies their own `Save_Session_*.zip`.*

**1 — Capture panel A for real (measured field).** Preferred, reproducible, headless:

```
python -m raman.app.gui_capture --session <path>\Save_Session_*.zip --out <outdir> --scenario compute_readouts
```

(`src/raman/app/gui_capture.py:483 _scenario_compute_readouts`, registered as `"compute_readouts"` at :1233.) It switches to **Targeting Setup**, clears the restored `fl` values so what is pinned is what the click computed, presses the real button, and writes `targeting_compute_readouts.png` plus **`compute_readouts_fingerprint.json`** — take the colourbar and panel-C y-limits from that file's `min` / `max`, and the cell count from `n_cells` / `n_readouts`. For the whole-app tour instead, drop `--scenario`: it captures each central mode (File / Targeting Setup / Explore / Results) through the real router.

**2 — Or drive it by hand** (`python src/raman/app/napari_explorer.py --config configs/config.yaml`), Targeting Setup mode, exact control names:
- group **`Load Fluorescence Channel Image`** → **`Load…`**, then **`Rotate Fluorescence Image 90°`** if orientation needs it;
- tick **`Apply Flatfield Correction`**, **`Method:`** = **`Smooth Polynomial`**;
- click **`Compute Per-Cell Readouts`** — the indicator below it flips from **`Readout Not Computed`**;
- group **`Display`** → toggles **`Bright Field`** + **`Fluorescence 1`** both on, **`Fluorescence Color`** = blue, **`Fluorescence Opacity`** to taste.
Screenshot the canvas crop; that is panel A.

**3 — Match the false-colour style to the app's existing per-cell scalar layer.** The mechanism panel B mimics already ships: Explore mode → **`Refresh From Current Scan`** → toggle **`Heatmap: Band A`** with the colormap combo set to **`viridis`** (options are `magma, inferno, viridis, plasma, cividis, turbo, gray`). Implementation to copy for LUT, opacity and colourbar behaviour: `src/raman/app/explore_window.py:666 _redraw_bf_fills` (heat branch — note the scale is grounded at `vmin = 0` with `vmax` = the max finite value, *not* a percentile) and `_get_cmap` at `:158`. The pure, Qt-free colour helpers to reuse are `continuous_colors()` and `continuous_range()` in `src/raman/analysis/sweep_coloring.py:64,39`. Reproducible capture of that style: `--scenario band_a_1700`. Per-layer visibility/opacity/colour/thickness contract, and where a future `virtual_stain` layer key would be added: `src/raman/core/layer_display.py` (`LAYER_KEYS` = `cell_fills, excluded_cells, cell_outlines, cell_centroids, nucleus_overlay, raman_points`).

**4 — What must exist before this figure becomes real** (each is a prerequisite, in order):
- `experiments/livedead_ml_experiment.py` currently fails on a stale `import preprocess` left by the package migration — fix it, then port it into the app rather than re-running the ad-hoc script.
- **`batch_id` in the data model + the split choke-point** (program plan §A1, Task 0.9). Without ≥2 batches, honest LOBO is undefined and the trust badge is pinned at `EXPERIMENTAL` — the figure's badge is *correct today* and only changes when a second plate exists.
- **Conformal per-cell intervals, the applicability-domain / abstain check, and a reliability curve** — program plan finding 11, "add conformal prediction, an OOD/abstain check, and a reliability curve before any 'virtual stain' ships."
- **Phase 5, "ML deep models + virtual staining"** (program plan phase table), which depends on Phase 4 and Phase 0 (A8).
- A per-cell **predicted-score column** alongside the measured readouts, plus a new false-colour layer key, so the render can be produced by the same code path as `Heatmap: Band A`.

When all five land, re-shoot panels B and C from the app, delete the `SCHEMATIC — NOT MEASURED` text and the `SPECIFIED, NOT BUILT` stripes, and replace every `[PLACEHOLDER — presenter to supply]` with the run manifest's values.

**Prompt for a graphics AI**

A flat 16:9 scientific slide, white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left: "A virtual stain must arrive with an interval and the right to refuse"; "ML" and "G12" top-right. Two equal image panels side by side, each a greyscale brightfield micrograph crop with nine identical cell outlines stroked 2 px amber `#E8B10A`; each cell interior filled 70 % opacity through a viridis ramp. Left panel "A · Measured stain — Live/Dead (Fixable Blue, UV-excited)" with a solid 3 px `#1F2937` top rule. Right panel "B · Predicted stain — from the 532 nm Raman spectrum alone" with a dashed 3 px green `#17A81A` top rule, the words "SCHEMATIC — NOT MEASURED" in grey `#5B6572` inside, a vertical-hatched `#98A1AC` stripe along its bottom edge captioned "SPECIFIED, NOT BUILT", and one cell filled instead with 45° grey hatch plus a "✕", labelled "ABSTAINED — outside the model's applicability domain". A narrow right column holds a vertical viridis colourbar labelled "Live/Dead FL intensity (mean camera counts in outline, flat-field corrected)" with both ticks reading "[PLACEHOLDER — presenter to supply]", and a chip outlined 1.5 px crimson `#C0392B` reading "TRUST BADGE: EXPERIMENTAL". Beneath, a short wide plot: nine cell ids on x, one filled dark circle (measured) and one open dashed green ring with a vertical green interval bar (predicted) per id. Bottom strip: a 3 px green left rule and the sentence "The product is not a pretty picture — it is a per-cell interval plus the right to refuse; this render is the display contract, not a result."

---
