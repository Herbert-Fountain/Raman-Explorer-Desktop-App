# Pipeline — 9 figures

| ID | Status | Priority | Title |
|---|---|---|---|
| F19 | REFERENCE-SLIDE | core | The platform end to end: question → virtual stain (S1–S18, three actor lanes, six phases) |
| F20 | KEEP | core | The six-phase progress strip: BENCH → REGISTER → PLAN → ACQUIRE → RE-JOIN → MODEL |
| F21 | KEEP | core | Three nested loops with three different clocks: band, visit, batch |
| F22 | KEEP | core | From a drawn gate to stage coordinates: one planner, eight counted stages |
| F23 | MERGE→F35 | supporting | Focal Z-banding: landmark Z → focus surface → one point list per band → merge |
| F24 | KEEP | core | Four coordinate frames and one string: how a laser spot keeps its cell identity |
| F25 | MERGE→F36 | core | What we do to a spectrum — and the two per-cell layers it produces |
| F26 | KEEP | core | Where the handoffs break: the pipeline's fracture points |
| F27 | MERGE→G02 | supporting | Adding stain N+1: the platform is a protocol with four reject gates |

---

> **REVISION: REFERENCE-SLIDE** — The S1-S18 x 3 lanes x 6 phases rail is the most complete process object in the deck and the only one showing operator/app/instrument lanes - but it cannot be read live. Hand it out; F20 carries the six-phase spine on stage.

> **COMPLEXITY FIX** — ~27 simultaneous elements (S1-S18 x three actor lanes x six phase bands), and it is the deck's first structural figure - so the audience is lost early.
>
> *Fix:* Split by role. On stage: F20's six labelled phase boxes with the two instrument air gaps drawn as the only two red seams. Off stage: the full S1-S18 lane rail as a printed reference-slide, cited by number when a question needs it.

### F19 — The platform end to end: question → virtual stain (S1–S18, three actor lanes, six phases)

**Section:** Pipeline · **Priority:** core · **Type:** single-canvas horizontal flow, 3 actor lanes, 18 stage boxes grouped into 6 shaded phase columns, persistence strip beneath, return arrow S18→S1

**Why this figure exists**

The audience arrives believing this is "we measured some Raman spectra and did stats." This figure replaces that with the real shape: a closed loop that begins at a wet-lab question, crosses two instruments that never exchange a coordinate, and ends with a stain score predicted on a cell that was never stained. It answers the question every reviewer asks in the first two minutes — *why does this need a whole desktop application?* — by showing the instrument lane occupied exactly twice, with eleven software stages in between whose entire job is to manufacture the coordinate correspondence that no instrument supplies. It is also the deck's index: every later figure is captioned `S07 · PLAN`-style against the rail defined here, so this figure fixes the canonical S-numbering. Without it, a talk this wide loses the thread by slide five and the S-numbers on every detail figure are orphaned.

**The one takeaway**

*One label-free Raman measurement, joined cell-by-cell to a fluorescence ground truth, becomes a model that predicts that stain without staining — and the software exists because the fluorescence imager and the Raman microscope share no coordinate system.*

**What it must show**

**Canonical S-numbering (this figure defines it; 18 stages in 6 phases, 4/4/4/2/3/1).** Note for the deck: the working notes drafted an S1–S20 variant; the binding rail is 18 segments (VISUAL_SYSTEM §5), so this mapping wins and earlier briefs' placeholder stage numbers should be reconciled to it.

- **PHASE A · BENCH** (HUMAN lane, 3 boxes + 1 instrument box)
  - `S01 Question` — the biological question.
  - `S02 Seed + dose` — pHDF passage 4, 50,000 cells/well, 10 × 10 mm glass coverslip in each well of one 24-well plate; H₂O₂ by row (A = 0, B = 50, C = 100, D = 200 µM); harvest Day 3 (cols 1–3) / Day 5 (cols 4–6). *(docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md §1–§2)*
  - `S03 Stain + fix` — stain live → wash (PBS) → fix 2% PFA → image; one stain per coverslip; **columns 1 and 4 are left unstained** as the stain-artifact baseline. *(protocol §1 table, §6)*
  - `S04 BF + FL image` — **INSTRUMENT lane, touch 1**: brightfield + fluorescence on a separate imager. *(protocol §6 step 5)*
- **PHASE B · REGISTER** (SOFTWARE lane, 4 boxes; two of them human-touched)
  - `S05 Load images` — QGroupBox `Load Bright Field Image` → `Add Tiff File`, and `Load Fluorescence Channel Image`. *(targeting_window.py:336, :339, :1931)*
  - `S06 Landmark fit` — `Landmarks: Pixel ↔ WITec Stage Coordinates (in µm)`; least-squares fit; **GATE: abort if fit RMS > 5.0 µm**, `landmark_min_count: 3`. *(targeting_window.py:357, :1633; config.yaml:152, :163)*
  - `S07 Segment + edit` — `Segment Cells` (Cellpose on the BF tiff) + `Segment Nuclei (Brightfield, aiSEGcell)`; human `Draw New` / `Redraw Selected` / `Delete Selected` + `Excluded cells`; `min_cell_area_um2: 40.0` debris cutoff. *(targeting_window.py:1214, :1270, :757–759, :848–850, :732; config.yaml:128, :178)*
  - `S08 FL readouts` — `Compute Per-Cell Readouts`. **Method, stated on the canvas: per-cell fluorescence = the mean pixel intensity inside the cell outline.** *(targeting_window.py:1953; fl_channels.py:66–78 `cell_mean_intensity`)*
- **PHASE C · PLAN** (SOFTWARE lane, 4 boxes)
  - `S09 Gate + name` — `Fluorescence Gate`, area × FL dot plot, sliding threshold or `Polygon Gate`, then `Name This Group`. *(explore_window.py:2238, :2220, :2224)*
  - `S10 Place points` — `points_per_cell: 5` (p0 = centre), `centroid_erosion_px: 2`, `blank_count: 10` at `blank_min_distance_um: 30.0`, `rng_seed: 42`. *(config.yaml:180, :186, :179, :184, :185)*
  - `S11 Focal Z-bands` — `Focal Z-Banding` → `Compute Bands`; needs ≥ 6 focus-Z landmarks; band width = 2 × tolerance, **set-Z = bin centre by construction**. *(targeting_window.py:1668, :1683; targeting_acquisition.py:315–316; focal_bands.py:1–9)*
  - `S12 Export CSV` — `Export WITec Coordinates`. *(targeting_window.py:1734, :1740)*
- **PHASE D · ACQUIRE** (the handoff, 2 boxes)
  - `S13 Import + set Z` — **the only box that geometrically straddles two lanes (HUMAN / INSTRUMENT)**: the operator imports each band CSV into WITec Control 6 (manual Ch 9 §9.4) and dials the stage Z once per band from the manifest.
  - `S14 Acquire 532 nm` — **INSTRUMENT lane, touch 2**: 532 nm, objective `Zeiss EC Epiplan-Neofluar Dic 20× / 0.5`, 1024 (n spectral channels). *(config.yaml:22–24, :31)*
- **PHASE E · RE-JOIN** (SOFTWARE lane, 3 boxes)
  - `S15 Merge bands` — `Load Band Result` (one per focal band; the plural bulk loader and the whole-population `Load Raman Scan File` were removed 2026-07-22) → `parse_point_name` inverts the export naming `{group}c{cid}_p{k}`, anchored on `c(\d+)_p(\d+)$` so a group prefix containing `_` still parses; also `blank_{nnn}`, legacy `cell_{nnnn}`. **This regex is the entire spectrum→cell identity link.** *(targeting_window.py:1117; pointlist_results.py:20–51)*
  - `S16 Ingest choke-point` — `analysis_ingest.build_art_from_merged`: one door for every spectrum; drops excluded cells from every output array; raises `DataModelError` if a committed well has measured cells with no matching label; preprocesses per-cell means **and** per-point spectra with the *same fitted instance* — despike (Whitaker–Hayes, threshold 7.0, window ± 4) → crop [370, 3100] cm⁻¹ → arPLS (λ = 1 × 10⁶) → Savitzky–Golay (window 9, polyorder 3) → L2; ends at `RamanDataset.validate_or_raise`. Stored float32, computed float64. *(analysis_ingest.py:38, :41, :109, :149, :190, :228; config.yaml preprocess block)*
  - `S17 Statistics` — Results tabs, real names in order: `Ask · Clustering · Heatmap · Group Stats · Band Assignments · Field Reconstruction · Shape Clusters`. *(analysis_panel.py:74–91)*
- **PHASE F · MODEL** — **drawn dashed / vertical-hatched: SPECIFIED, NOT BUILT** (`src/raman/analysis/ml/` does not exist — verified by directory listing).
  - `S18 Model → virtual stain` — governed split choke-point → model zoo → leave-one-batch-out CV → registry → one spectrum fanned out to every registered stain model, each score shipping a conformal interval, an applicability-domain abstain and a trust badge. *(2026-07-15-ml-tab-design.md §11, §12.1, §13)*
- **The struck-out path (the reason the software exists):** a dashed `PROBLEM` arrow drawn directly from S04 to S14 inside the instrument lane, `✕` at its midpoint, labelled `no shared coordinate frame`.
- **Persistence strip — 5 real save points, real formats:** `.tif` (S04) · WITec Import-CSV per band (S12) · WITec Exported ASCII-File (S14) · session `.zip` (S16) · model package `.zip` (S18, planned).
- **Honest-status chip under Phase F:** `baseline to date: ρ ≈ 0.42 (unitless) · AUC ≈ 0.69 (unitless) · n ≈ 1,600 cells · single batch, random k-fold` *(ml-tab-design.md:24, :181)*.

**Layout**

Single canvas, one panel, no locator inset (§5 explicitly omits it on F19 — that space stays empty).

- **Title band** y 0.45–1.20: title at TITLE 28/600, left margin; `PIPELINE` right-aligned in ANNOTATION caps `INK-2`; `F19` in ANNOTATION mono above it.
- **Lane-name gutter** x 0.55–1.70 (1.15 in): three names in LABEL caps, +40/1000 tracking, right-aligned at x = 1.62 — `HUMAN`, `SOFTWARE`, `INSTRUMENT`, top→bottom. A 3 px full-colour accent bar sits at x = 0.55 down each lane's height.
- **Flow area** x 1.70–12.78 (11.08 in). **Six phase columns, each 1.76 in wide, 0.10 in gaps:** A 1.70–3.46 · B 3.56–5.32 · C 5.42–7.18 · D 7.28–9.04 · E 9.14–10.90 · F 11.00–12.76.
- **Phase header row** y 1.30–1.62: phase name centred in each column, LABEL caps +40/1000 — `BENCH · REGISTER · PLAN · ACQUIRE · RE-JOIN · MODEL` — over a 1 px `RULE` tick.
- **Lane block** y 1.68–5.28, three 1.20 in lanes: HUMAN 1.68–2.88 · SOFTWARE 2.88–4.08 · INSTRUMENT 4.08–5.28.
- **Stage boxes:** 1.60 in wide (column width less 0.08 in each side), 0.27 in tall for one-line names, 0.40 in for the two-line S16. Within a phase column, a lane's stages stack vertically and read top→bottom; the S-number makes the order explicit. Each box = a 0.34 in left number chip (`S07`, LABEL 16/500) + the name at LABEL 16/500 in the remaining 1.26 in. Occupancy: A→HUMAN 3 boxes + INSTRUMENT 1; B→SOFTWARE 4; C→SOFTWARE 4; D→S13 straddling the HUMAN/INSTRUMENT boundary (centred on y = 4.08, 0.40 in tall) and S14 in INSTRUMENT; E→SOFTWARE 3; F→SOFTWARE 1 tall box (0.90 in, three lines).
- **Arrows:** 2 px `INK-2` dataflow arrows with open 30° V-heads connect consecutive stages; the payload name rides the arrow in ANNOTATION mono at the four inter-phase crossings only (`.tif` → `band_NN_z±dd.d.csv` → `[Data] .csv` → `session .zip`). The A→B and C→D crossings each pass a vertical 1 px dashed `RULE` "air gap" line.
- **Persistence strip** y 5.38–5.98: a full-width `PANEL` band with a 1 px `RULE` top border, containing five file chips x-anchored under their save-point stage, each two ANNOTATION-mono lines.
- **Return band** y 6.08–6.52: one 2 px `INK` causality arrow, filled triangular head, sweeping right→left from beneath Phase F to beneath S01, label centred above it.
- **Takeaway strip** y 6.65–7.10: 3 px left rule in `RAMAN-532`, sentence at HEAD 20/600 `INK`.
- **Reading order:** title → lane names → phase headers L→R → S01…S18 → struck instrument-lane arrow → persistence strip → return arrow → takeaway. **Canvas share:** lanes + stages ≈ 66 %, persistence strip ≈ 11 %, return band ≈ 8 %, phase headers ≈ 6 %, chrome ≈ 9 %.

**Color & style application**

- Lane bands: `HUMAN` `#A8623C`, `SOFTWARE` `#46618C`, `INSTRUMENT` `#3A3F45`, each at 12 % tint with a 3 px full-colour left accent bar (motif §6.6).
- Stage boxes: `PANEL` `#F5F7FA` fill, 1 px `RULE` `#C7CDD6` border, 4 px left accent bar in the owning actor's colour. **Human-touched software stages (S06, S07, S09) use `UI-LAYER`** — `#EDD9CE` fill with a 1.5 px `HUMAN` `#A8623C` stroke — the deck's existing encoding for "where the human touches the software". Only S13 straddles geometrically.
- Phase columns: alternating `PAPER` `#FFFFFF` / `PANEL` `#F5F7FA` backgrounds behind the lane tints, bounded by 1 px `RULE` verticals. **Phase F column and its S18 box: no fill except vertical `NEUTRAL-3` `#98A1AC` hatch, 1.5 px dashed `#98A1AC` border**, with `SPECIFIED, NOT BUILT` in ANNOTATION caps at its bottom-right (§6.11).
- Guards: two `FIX` `#0F766E` chips with a white `✓` — one on S06 (`GUARD RMS ≤ 5.0 µm`), one on S16 (`GUARD one door`). No other teal on the canvas.
- The forbidden path: 2 px `PROBLEM` `#C0392B` dashed arrow, `✕` midpoint, reason in ANNOTATION `PROBLEM` (§6.7). It is the only crimson object and it is struck-through, never a same-shape sibling of a green mark — this is what keeps the green/crimson deuteranopia pair legal.
- Physical register appears only as two 0.20 in inset marks: an `FL1` `#2E74D9` fluorescence tile (35 % tint, 1 px border) inside S04, and a `RAMAN-532` `#17A81A` spectrum sparkline inside S14. S18's output score is drawn `RAMAN-532` **dashed** (`PREDICTED`), never solid.
- The unstained-arm callout on S03 uses the `BLANK` motif: no fill, 1.5 px `#5B6572` dashed outline.
- Type: Inter throughout; JetBrains Mono for every literal file name, point-name string and config key. Nothing below 13 pt.

**Annotations & callouts**

- Title: `The platform end to end: question → virtual stain`
- Phase headers: `A · BENCH` `B · REGISTER` `C · PLAN` `D · ACQUIRE` `E · RE-JOIN` `F · MODEL`
- Struck arrow: `no shared coordinate frame`
- Instrument-lane chip (left, ANNOTATION `INK-2`): `2 boxes · 0 coordinates exchanged`
- Air-gap tick, C→D: `a file crosses by hand`
- S03 callout: `cols 1 / 4 UNSTAINED — the stain-artifact baseline`
- S06 guard chip: `✓ GUARD · abort if fit RMS > 5.0 µm`
- S08 method line: `per-cell FL = mean pixel intensity inside the outline`
- S15 method line: `join key = c{cell_id}_p{sub}`
- S16 guard chip: `✓ GUARD · every spectrum walks through one door`
- Phase F chips: `SPECIFIED, NOT BUILT` and `baseline: ρ ≈ 0.42 · AUC ≈ 0.69 · n ≈ 1,600 cells · single batch`
- Persistence strip chips: `.tif — A1_-1_1_1_Bright Field_001.tif` · `band_NN_z±dd.d.csv + band_manifest.csv — Name,X[µm],Y[µm], no header, 4 dp` · `WITec Exported ASCII-File .csv — comma-delimited, header ends at [Data], 1024 (n channels)` · `session .zip — manifest.json + 7 × .npz` · `model package .zip — manifest.json + preprocessor.json + weights (planned)`
- Return-arrow label: `Repeat the whole plate on a second day — replicate-day 2 is the held-out test set`
- Acquire footnote, ANNOTATION `INK-2`: `Laser power, integration time and accumulations for targeted runs: [PLACEHOLDER — presenter to supply]`
- Takeaway: `One label-free Raman measurement, joined cell-by-cell to a fluorescence ground truth, becomes a model that predicts that stain without staining — because the two instruments share no coordinate system.`

**Deliberately omitted**

- Per-stage parameters (5 points/cell, 10 blanks, 3.0 µm hex pitch, arPLS λ) beyond the four printed — the PLAN and Methods figures own them.
- Performance numbers (the measured ≈ 36.3 s well→well "Open well") — Engineering section, not the map.
- The 24-well plate map itself — F10 owns it; S02 only names the design.
- The statistics machinery (permutation FWER / FDR, Phipson–Smyth) — S17 is a box here, a section elsewhere.
- The locator inset — §5 explicitly omits it on F19; this figure *is* the rail.

**Data / assets needed**

None — fully schematic. Every string, file format, gate value and module name above is verified in the repo (`configs/config.yaml`, `src/raman/targeting/targeting_window.py`, `src/raman/targeting/pointlist_export.py`, `src/raman/session/pointlist_results.py`, `src/raman/analysis/analysis_ingest.py`, `src/raman/analysis/analysis_panel.py`, `src/raman/session/session_io.py`, `src/raman/imaging/fl_channels.py`, `src/raman/imaging/focal_bands.py`, `docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md`, `docs/superpowers/specs/2026-07-15-ml-tab-design.md`). Presenter must supply only the acquisition placeholder line (laser power, integration time, accumulations for targeted runs — the protocol marks these `[FILL IN]` and `acquisition_time.py` deliberately estimates integration time only).

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in light-background slide, Inter type, no shadows or 3D. Title top-left "The platform end to end: question → virtual stain"; "PIPELINE" and "F19" top-right in grey `#5B6572`. Below, three stacked horizontal swimlanes labelled HUMAN, SOFTWARE, INSTRUMENT, tinted 12 % of `#A8623C`, `#46618C`, `#3A3F45`, each with a 3 px full-colour left bar. Across them, six equal shaded phase columns headed BENCH, REGISTER, PLAN, ACQUIRE, RE-JOIN, MODEL, containing 18 small numbered boxes (`#F5F7FA` fill, 1 px `#C7CDD6` border, coloured left accent): S01 Question, S02 Seed + dose, S03 Stain + fix (human); S04 BF + FL image (instrument); S05 Load images, S06 Landmark fit, S07 Segment + edit, S08 FL readouts; S09 Gate + name, S10 Place points, S11 Focal Z-bands, S12 Export CSV; S13 Import + set Z straddling human/instrument, S14 Acquire 532 nm (instrument); S15 Merge bands, S16 Ingest choke-point, S17 Statistics; S18 Model → virtual stain. Boxes S06, S07, S09 use `#EDD9CE` fill with `#A8623C` stroke. The MODEL column is vertical-hatched grey with a dashed border and the caption "SPECIFIED, NOT BUILT". Connect boxes with 2 px grey open-headed arrows. In the instrument lane draw one dashed crimson `#C0392B` arrow from S04 to S14 with a ✕ and the words "no shared coordinate frame". Beneath everything, a grey file-format strip and a right-to-left black return arrow.

---

### F20 — The six-phase progress strip: BENCH → REGISTER → PLAN → ACQUIRE → RE-JOIN → MODEL

**Section:** Pipeline · **Priority:** core · **Type:** single-row chevron strip, six segments, active segment lit, small return arrow closing the loop

**Why this figure exists**
F19 shows the whole platform as 18 numbered stages across three actor lanes; it is correct and it is unrepeatable — nobody re-reads an 18-box diagram on slide 34. But this talk is unusually wide (wet lab → registration → instrument handoff → statistics → ML roadmap), and an audience loses the thread within about three slides of any one of those. F20 is the compact companion: a one-line strip pinned at 1/8 slide height on every subsequent slide, with the current phase lit, so the S-numbering becomes habitual rather than announced. Without it the presenter re-orients verbally before every detail slide ("so this is back in the targeting part…"), which costs a sentence each time and still leaves the software reviewer and the PI tracking different maps. It also does one honest job for free: the MODEL segment is dashed in every single appearance, so no one leaves thinking the ML tab ships today — verified, `src/raman/` contains `core, session, imaging, analysis, targeting, app` and **no `ml/` directory**, and the spec states plainly "there is **no supervised ML in the shipped app**" (`docs/superpowers/specs/2026-07-15-ml-tab-design.md:24`).

**The one takeaway**
*Every slide in this talk sits inside exactly one of six phases — and the strip tells you which.*

**What it must show**

Six segments, left to right, each carrying phase name + stage range inside, and actor tag + a three-item content line beneath. All content verified against the repo:

- **1 · BENCH · S1–S5 · HUMAN** — `culture · perturb · stain · BF+FL image`. pHDF passage 4, 50,000 cells/well, 10 × 10 mm glass coverslip in each well of one 24-well plate; unstained control arm = columns 1/4 (`docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md` §1 table, §2 checklist). *Note for the presenter: the fluorescence imager is an instrument, but it sits inside BENCH here; the strip's INSTRUMENT fill marks only the WITec handoff. F19 is where the two-instrument-touch story is told.*
- **2 · REGISTER · S6–S9 · SOFTWARE** — `landmark fit · segment · per-cell FL`. Verified literal panel titles: `Load Bright Field Image` (`src/raman/targeting/targeting_window.py:336`), `Landmarks: Pixel ↔ WITec Stage Coordinates (in µm)` (`:357`), `Segment Cells` (`:1214`), button `Compute Per-Cell Readouts` (`:1953`).
- **3 · PLAN · S10–S13 · SOFTWARE** — `FL gate · 5 points/cell · focal Z bands`. Verified: `points_per_cell: 5`, `blank_count: 10`, `blank_min_distance_um: 30.0`, `min_cell_area_um2: 40.0`, `rng_seed: 42` (`configs/config.yaml`, targeting block).
- **4 · ACQUIRE · S14–S15 · INSTRUMENT** — `WITec Control 6 · 532 nm · 1024 channels`. Verified: the export CSV is WITec Control user-manual Ch 9 §9.4 Import-CSV format, 3 columns `Name, X[µm], Y[µm]`, no header, alphanumeric names (`src/raman/targeting/pointlist_export.py` module docstring); `expected_size_graph: 1024` (`configs/config.yaml:31`). **This is the only instrument-owned segment and gets the densest fill.**
- **5 · RE-JOIN · S16–S18 · SOFTWARE** — `parse name · ingest choke-point · statistics`. Verified: `build_art_from_merged` is the single door, cell-id join carried by the exported point name (`src/raman/analysis/analysis_ingest.py` module docstring); preprocessing `despike (Whitaker-Hayes, threshold 7.0, window 4) → crop [370.0, 3100.0] cm⁻¹ → arPLS (lam 1e6) → Savitzky-Golay (window 9, polyorder 3) → L2` (`configs/config.yaml:52–74`); statistics = exact permutation p-values, Phipson–Smyth `(count+1)/(n_perm+1)`, with max-statistic FWER and permutation-FDR (`README.md:36–38`).
- **6 · MODEL · S19–S20 · SOFTWARE, DASHED** — `governed split · model zoo · virtual multiplex`, with the status word `NOT BUILT`. Verified as above; LOBO grouping and the governed split choke-point are `ml-tab-design.md` §7 / §13.
- **Return arrow**, right end back to left end, labelled `Next plate — LOBO needs ≥ 2 batches`. Verified: the choke-point "refuses to emit a 'generalization' metric when `n_batches == 1`" (`ml-tab-design.md` §7); protocol §9 "Repeat the entire plate on a separate day" / "Use Replicate-day 2 as the held-out test set" (`protocol.md:183–184`).

**Numbering reconciliation (state once, then never again):** the six phases span S1–S20, but only **S1–S18 are built** — BENCH 5 + REGISTER 4 + PLAN 4 + ACQUIRE 2 + RE-JOIN 3 = 18. That is exactly why the deck's locator-inset rail (§5 of the visual system) has 18 segments: MODEL's S19–S20 are roadmap and live outside the rail, drawn dashed on this strip only. Do not renumber; F20's ranges are slaved to F19 and must be edited in one place.

**Layout**

Canvas 13.333 × 7.5 in. Title band top-left, single line: `The six-phase progress strip` (the full 88-character brief title does not fit one line at TITLE 28 pt; the six phase words are already in the graphic, so nothing is lost). `PIPELINE` right-aligned on the same baseline, `F20` in ANNOTATION mono above it. **No locator inset** — F20 is the map itself (visual system §5); keep the bottom-right 2.60 × 0.52 in region empty.

- **Panel A — the artifact, drawn at true deployment size.** y 1.35–2.37, full live width 12.23 in. Six interlocking chevrons: body width 2.04 in each, notch depth 0.13 in, 0.03 in gap between segments. Inactive segment height 0.86 in; the active segment is 1.02 in and grows *upward*, so all six share a common baseline. Inside each, left-aligned 0.16 in from the body edge: line 1 = phase name, LABEL 16 pt weight 500, ALL CAPS, +40/1000 letterspacing; line 2 = stage range (`S10–S13`), ANNOTATION 13 pt. Below the strip, outside it, two ANNOTATION lines per segment: actor tag in caps, then the three-item content phrase. **ACQUIRE is the lit segment in this master rendering.** A 0.10 in solid INK triangle sits centred beneath the active segment as a "you are here" tick.
- **Return arrow**, y 2.44–2.66: a 1.5 px polyline leaving the right point of MODEL, dropping 0.14 in, running left the full width, and rising into the left edge of BENCH with an open 30° V-head. Label centred beneath, ANNOTATION.
- **Panel B — three deployment states**, left 8 columns (x 0.55–8.61), y 2.95–6.05. Three copies of the same strip at 65 % scale (7.95 × 0.56 in each), stacked with 0.26 in gaps, each with an ANNOTATION caption 0.20 in above it naming the slide it would be pinned to: (i) `S07 — landmark registration` → REGISTER lit; (ii) `S13–S14 — export, then the handoff` → **PLAN and ACQUIRE both lit** (the span case); (iii) `S19–S20 — the ML roadmap` → MODEL lit, still dashed.
- **Panel C — reading rules**, right 4 columns (x 9.28–12.78), y 2.95–5.70. HEAD-size heading `How to read it`, then five ANNOTATION lines, no bullets glyphs, 0.26 in leading.
- **Takeaway strip**, y 6.65–7.10, full width, 3 px left rule in `SOFTWARE` `#46618C` (four of six segments are software-owned).

Reading order: A (the thing) → return arrow → B (how it behaves) → C (the rules). Approximate canvas share: A + arrow 26 %, B 42 %, C 18 %, chrome 14 %.

**Color & style application**

Only two fills, so the six same-shape chevrons pass the ≥25 L* greyscale rule (visual system §3):

- **Generic segment fill** `PANEL` `#F5F7FA` (dark `#1B2129`), 1 px `RULE` `#C7CDD6` border (dark `#39414B`).
- **ACQUIRE fill** `INSTRUMENT` `#3A3F45` at 45 % tint = `#A6A9AB` (dark variant: the dark-column `INSTRUMENT` value `#8B949E`), text on it `INK` `#1F2937` (dark: `PAPER` `#12161B`). ΔL* ≈ 27 from the generic fill; both text pairs clear 4.5:1. This is the "boldest fill", permanent, active or not — the handoff must be visible at strip size.
- **Actor top bar**, 4 px, full segment width: `HUMAN` `#A8623C` (BENCH), `SOFTWARE` `#46618C` (REGISTER, PLAN, RE-JOIN, MODEL), `INSTRUMENT` `#3A3F45` (ACQUIRE). Inactive segments show this bar at `NEUTRAL-1` `#DDE1E7`; the active segment shows it at full actor colour. Dark variants `#D08A62` / `#7C9BC9` / `#8B949E`.
- **Active state is geometry and stroke, never hue** — five redundant cues, all greyscale-safe: +0.16 in height, 2 px `INK` `#1F2937` outline (vs 1 px `RULE`), full-colour top bar, phase word promoted from `INK-2` `#5B6572` weight 500 to `INK` weight 600, and the INK triangle tick beneath.
- **MODEL segment** reuses motif 11 (architecture layer-block build status): 1.5 px `SOFTWARE` `#46618C` dashed `4,3` outline, plus a 4 px BUILD-STATUS stripe along its bottom edge, vertical-hatched `NEUTRAL-3` `#98A1AC`, with `NOT BUILT` in ANNOTATION caps `INK-2` at its bottom-right. Vertical hatch = planned/not-built, per the fixed hatch dictionary.
- **Return arrow** is a dataflow arrow (motif 7): 2 px `INK-2` `#5B6572`, open 30° V-head, payload label in ANNOTATION. It is not a causality arrow and must not take a filled triangular head.
- Nothing here uses `RAMAN-532`, `FL1`, `FL2`, `CELL-EDGE`, `NUCLEUS`, `SIG`, `PROBLEM` or `FIX`. Type is Inter throughout; no mono is needed (no machine strings appear on the strip itself).

**Annotations & callouts**

Title: `The six-phase progress strip` · Section tag: `PIPELINE` · ID: `F20`

In-segment (name / range): `BENCH` `S1–S5` · `REGISTER` `S6–S9` · `PLAN` `S10–S13` · `ACQUIRE` `S14–S15` · `RE-JOIN` `S16–S18` · `MODEL` `S19–S20`

Under each segment (actor / content): `HUMAN` `culture · perturb · stain · BF+FL image` — `SOFTWARE` `landmark fit · segment · per-cell FL` — `SOFTWARE` `FL gate · 5 points/cell · focal Z bands` — `INSTRUMENT` `WITec Control 6 · 532 nm · 1024 channels` — `SOFTWARE` `parse name · ingest choke-point · statistics` — `SOFTWARE` `governed split · model zoo · virtual multiplex` + `NOT BUILT`

Return arrow: `Next plate — LOBO needs ≥ 2 batches`

Panel B captions: `S07 — landmark registration` · `S13–S14 — export, then the handoff` · `S19–S20 — the ML roadmap`

Panel C, heading `How to read it`, five lines:
`Top bar colour says who acts: brown human, blue software, dark grey instrument.`
`Taller, outlined, bold = the phase this slide is in.`
`Dark fill on ACQUIRE = the one segment the app cannot do.`
`Dashed MODEL with vertical hatch = designed, not built.`
`A slide spanning two phases lights both — orientation, not exclusivity.`

Takeaway: `Every slide in this talk sits inside exactly one of six phases — and the strip tells you which.`

**Deliberately omitted**

- The 18 individual stage boxes — that is F19's job; repeating them defeats the compression this figure exists for.
- The three-lane actor swimlane — the actor is compressed to one top bar and one word per segment.
- A colour legend — six categories, all directly labelled, so §7 forbids it.
- Per-stage file formats and module names — they live on F19's "persisted as" strip and on the detail slides.
- Any number the presenter cannot defend (laser power, integration time, wall-clock per well) — none of those are in the repo and none belong on an orientation device.
- A greyscale proof panel — the greyscale constraint is satisfied by construction (two fills, ≥25 L* apart), not by demonstration.

**Data / assets needed**

None — fully schematic, and every string above is already verified against `configs/config.yaml`, `src/raman/targeting/targeting_window.py`, `src/raman/targeting/pointlist_export.py`, `src/raman/analysis/analysis_ingest.py`, `README.md:36–38`, `docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md`, and `docs/superpowers/specs/2026-07-15-ml-tab-design.md`. Two things the presenter must supply: **(a)** confirmation that F19 ships with the same S-ranges (F20 must be regenerated if F19's numbering moves), and **(b)** the deck template's actual pinned position for the strip on subsequent slides — `[PLACEHOLDER — presenter to supply]`.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide, white `#FFFFFF`, Inter type, no shadows or 3D. Top-left title `The six-phase progress strip` at 28 pt; right-aligned `PIPELINE` and `F20` in grey `#5B6572`. Main element: one horizontal row of six interlocking chevron segments spanning 12.23 in, 0.86 in tall, each with a 4 px colour bar along its top edge and two lines of text inside — an all-caps phase name at 16 pt and a stage range at 13 pt: `BENCH S1–S5`, `REGISTER S6–S9`, `PLAN S10–S13`, `ACQUIRE S14–S15`, `RE-JOIN S16–S18`, `MODEL S19–S20`. Fill five segments `#F5F7FA` with a 1 px `#C7CDD6` border; fill ACQUIRE darker, `#A6A9AB`. Top bars: BENCH `#A8623C`, ACQUIRE `#3A3F45`, all others `#46618C`; inactive bars are `#DDE1E7`. Light ACQUIRE only: 2 px `#1F2937` outline, full-colour bar, bold label, 0.16 in taller, small solid triangle beneath. Draw MODEL with a dashed `#46618C` outline and a vertical-hatched grey stripe reading `NOT BUILT`. Under each segment print an actor word (`HUMAN`, `SOFTWARE`, `INSTRUMENT`) and a short content phrase at 13 pt grey. Below, a thin grey arrow loops from the right end back to the left, labelled `Next plate — LOBO needs ≥ 2 batches`. Bottom: a 3 px `#46618C` rule and the sentence `Every slide in this talk sits inside exactly one of six phases — and the strip tells you which.`

---

### F21 — Three nested loops with three different clocks: band, visit, batch

**Section:** Pipeline · **Priority:** core · **Type:** three concentric arrowed rings, 4–5 nodes each, S-numbers printed on nodes, radial clock annotation per ring

**Why this figure exists**

The master workflow figure draws the platform as a line, and a line is a lie: nothing here runs once. An audience that has just seen S1→S18 assumes the whole thing turns at one rate, and then cannot follow why the code cares so much about the difference between a well, a round and a batch. This figure re-draws the same stages as three nested cycles turning at three different rates, so that every hard rule that follows has a visible reason: one-cell-one-round exists because the *visit* loop can revisit a sample the *band* loop already touched; the frozen brightfield reference frame exists because only the visit loop's coordinate mapping drifts; and the refusal to report generalization at `n_batches == 1` exists because the *model* loop has, so far, turned once. Without it, the statistics and ML sections both open with an unexplained bookkeeping lecture. With it, they open with "here is which ring that guarantee protects".

**The one takeaway**

*Three nested cycles, not a pipeline — band, visit, batch — and every rule in the data model exists to stop a fast loop's label riding along with a slow loop's spectrum.*

**What it must show**

- **RING 1 (innermost) — the focal-band measurement loop, 5 nodes, clockwise.** `S11 · Place points` → `S12 · Bin to bands` → `S13 · Write band CSV` → `S14 · Set Z, acquire` → `S16 · Merge band` → back to the top. Unit of repetition = **one focal band**. Why it is a loop and not a line: each band's set-Z is the **bin centre**, which "guarantees every in-band target is within +/- tolerance of the acquired focus by construction (independent of the Z distribution)" (`src/raman/imaging/focal_bands.py`, module docstring) — so the operator refocuses **once per band** instead of once per point. Band width = **2 × tolerance**; the app's tolerance spinner defaults to **± 1.0 µm**, range 0.1–50.0 µm (`src/raman/targeting/targeting_window.py:1673-1679`), so the default band is **2.0 µm** wide.
- **Ring-1 artifacts, named literally.** One WITec-import CSV per band, filename `{base_name}_{NN}_z{+dd.d}.csv` (default `base_name = "band"`, e.g. `band_09_z+12.3.csv`), plus a manifest `{base_name}_manifest.csv` with columns **band, set_z_um, n_points, filename** (`src/raman/targeting/pointlist_export.py:123-150`). *Correction to the research material:* the filename is `band_NN_z…`, not `{base}_band_NN_z…`, and the manifest has **four** columns — `n_cells` is not written.
- **RING 2 (middle) — the per-visit / re-acquisition loop, 5 nodes, clockwise.** `S— · Re-mount coverslip` → `S07 · Re-fit pixel→stage` → `S12 · Re-fit focus surface` → `S— · Append Acquisition` → `S— · New cells only` → back. Unit of repetition = **one visit** (a re-mount on a later date). Enforcement: `candidate_cells()` returns only cells absent from `measured_cell_union()`, the **frozen union** — "a cell measured in an earlier round is one-cell-one-round and cannot be re-targeted"; `round_of_cell()` raises if two rounds claim the same cell (`src/raman/core/acquisition_session.py:52-75`).
- **The sentence at the centre of the rings.** "The brightfield image is a fixed reference frame: cell identities and outlines live in image coordinates and never change, so only the image-to-stage coordinate mapping (and the focus surface) must be re-fit per visit" (`docs/research/2026-07-15-lab-summary-challenges-and-approach.md:66-72`). This is the whole reason Ring 2 has only two re-fit nodes and not a re-segmentation node.
- **Ring-2 bookkeeping, on its clock card.** Each visit is an `AcquisitionSession` carrying `session_id`, `acq_date` (operator-confirmed ISO date, the storage-time value), `measured_cell_ids`, `coverslip_region`, `opened_at` and `focal_band_plan`. `acq_date` and the machine-stamped `opened_at` are deliberately separate — "two rounds hours apart on one day are the SAME storage duration", so `opened_at` is **audit only, never science** (`src/raman/core/acquisition_session.py:22-38`). `session_id` **is** the per-cell `round_id` value and the `round_backgrounds` key (module docstring, lines 7-9).
- **RING 3 (outer) — the model-improvement loop, 5 nodes, clockwise, dashed.** `S18 · Statistics + model` → `S— · How many more cells?` → `S02 · Design next plate` → `S— · New batch` → [GATE] → `S— · Retrain (LOBO)` → back. Unit of repetition = **one batch** = "one physical prep/day/operator run" (`docs/superpowers/specs/2026-07-14-experiment-plate-architecture-design.md:73-74`).
- **The gate on Ring 3 — the honest refusal.** A `GATE` diamond reading `n_batches ≥ 2?`. Verified text: the governed split choke-point "selects the **coarsest available grouping** and **refuses to emit a 'generalization' metric when `n_batches == 1`**, labelling any single-batch result loudly as *within-batch / optimistic*" (`docs/superpowers/specs/2026-07-15-ml-tab-design.md:112`). The reject arm carries the second half: until **≥ 3 batches** exist the data-sufficiency engine "plots the empirical learning-curve points with wide bootstrap bands and interpolates within the observed n-range only — it does *not* draw a fitted extrapolation to an asymptote" (`ml-tab-design.md:140`).
- **The bottom strip — the single most important sentence on the slide.** `well ⊃ round ⊃ batch`, "analysis reads the **coarsest grouping present**" (`experiment-plate-architecture-design.md:78-79`), and beneath it: "**cell-grouping** (keep a cell's points together — a multiple-instance *leakage control*) vs **batch-grouping** (leave a whole batch out — a *generalization estimate*)" — "Two different guarantees must never be conflated" (`ml-tab-design.md:111`).
- **The cross-ring contamination guard.** A struck-out path from a day-0 FL label to a later-round spectrum, closed by a `FIX` chip reading `n_gate_out_of_round`. Verified in code: "an FL gate is only valid for the round its FL image was taken in… a stale label would otherwise ride along with a day-21 spectrum — a mislabeling whose error grows with exactly the variable under study… Dropped labels are COUNTED, never silently discarded" (`src/raman/analysis/analysis_ingest.py:194-210`; counter surfaced at `:219`, regression-tested at `test_analysis_ingest.py:411`).
- **Ring-1 clock, with its own caveat.** `time_per_spot = integration_s × accumulations`; `total = cells × points_per_cell × time_per_spot`. The model is "deliberately SPECTROMETER INTEGRATION TIME ONLY", excludes stage-move / CCD-readout / manual per-band refocus, and is "an honest lower bound on wall-clock, not a wall-clock prediction" (`src/raman/core/acquisition_time.py:1-18`). Reference scale from the **untargeted** area scan: **5 accumulations × 1 s, 82 × 82 = 6,724 points, ~11 h** (`configs/config.yaml:24`). Routine targeting places **5 points per cell** and **10 blanks ≥ 30 µm from any cell centroid** (`configs/config.yaml:179-184`).
- **Build status, corrected against the research material.** Ring 1 = **BUILT**. Ring 2 = **BUILT AND MERGED TO MAIN**, not "partial" — `feat/reacq-build` merged in commit `56a1540` ("Append Acquisition", per-round `CalibrationRecord`, interrupted-round sidecar, round selector, Jonckheere–Terpstra storage-QC), plus `0320e81` for per-round blank provenance; the Acquisition Rounds panel and its `Append Acquisition` button are shipped UI (`src/raman/targeting/targeting_window.py:1147-1187`). Ring 3 = **DESIGNED ONLY**: "there is **no supervised ML in the shipped app** — `src/` has only unsupervised viz (PCA, UMAP/t-SNE, KMeans/HDBSCAN)" (`ml-tab-design.md:24`). Encode two verified states (solid = built, dashed = designed only) and print the status word on each clock card; **do not** invent a third line style for a "partial" state the repo does not support.
- **Footnote, one line only — the degenerate fourth loop.** One well at a time across a 24-well plate (`experiment-plate-architecture-design.md:24, 59`); measured cost of a well→well swap ≈ **36.3 s** (**13.2 s** load + **23.1 s** art rebuild) on a 1.5 GB session (`RESEARCH_NOTEBOOK.md:116, 417`). Not drawn as a ring — it has no cycle semantics, it is just iteration.
- **Flagged, unverified — must be reconciled before drawing.** The research material cites "**S18–S19**" for the statistics/model node, but the deck's locator rail is **18 segments, S1–S18** (`VISUAL_SYSTEM.md` §5). Resolve to a single number against F19 before the S-numbers are set. Nodes with no stage number on F19's rail print `S—`, never a blank.
- **Flagged, unverified — presenter only.** Integration time actually used for targeted runs; the real interval between visits; the number of batches acquired to date. All three appear as `[PLACEHOLDER — presenter to supply]`.

**Layout**

Standard 16:9 card, 13.333 × 7.5 in. TITLE band top-left, one line; section tag `PIPELINE` right-aligned on the same baseline in ANNOTATION caps, `INK-2`; `F21` in ANNOTATION mono directly above it. Body runs y = 1.30–6.55 in. **No locator inset** — `VISUAL_SYSTEM.md` §5 exempts F19/F20/F21 because they are the map; the bottom-right 2.60 × 0.52 in slot stays empty and nothing else may occupy it.

**Left region — the ring system (columns 1–7, x 0.55–7.61 in, ~55 % of the canvas).** All three rings are concentric on one centre at **x = 4.08 in, y = 3.92 in**. Radii: **Ring 1 = 0.95 in**, **Ring 2 = 1.72 in**, **Ring 3 = 2.48 in**, so the outermost ring spans x 1.60–6.56 and y 1.44–6.40 and clears the body box on every side.

Each ring is a full circle drawn **clockwise**, with a 2 px open-V arrowhead riding the arc **midway between every pair of adjacent nodes** (5 arrowheads per ring) so direction is unambiguous without a legend. Nodes sit at **72° intervals starting at 12 o'clock**; each node is a **0.16 in square** marker astride the ring line, `PANEL` fill with a 1.5 px stroke in that ring's hue. Node text is set **radially outward** from the marker: the S-number on the first line in ANNOTATION mono, the 2–3-word label beneath it in LABEL weight, both centred on the radius, maximum two lines. Ring 1's labels live in the 0.77 in annulus between R1 and R2; Ring 2's in the 0.76 in annulus between R2 and R3; Ring 3's outside R3.

**Centre disc:** a plain circle of radius **0.72 in** at the centre, `PANEL` fill, 1 px `RULE` border, holding three centred lines (HEAD / LABEL / ANNOTATION-mono, top to bottom).

**Two escape arrows:** short 2 px `INK-2` dataflow arrows crossing the annuli at roughly the 7-o'clock radius — one from Ring 1 outward to Ring 2, one from Ring 2 outward to Ring 3 — each carrying its payload name in ANNOTATION mono riding the arrow. Length ≈ 0.55 in each; they must not cross a node marker.

**Gate diamond:** a 0.55 in `GATE` diamond sitting **on Ring 3's circumference** at roughly 4 o'clock, between `S— · New batch` and `S— · Retrain (LOBO)`. Its pass arm continues along the ring (solid `INK`, label `PASS`); its reject arm exits radially outward as a dashed `PROBLEM` arrow, label `REJECT →` plus the consequence line.

**Contamination guard:** placed in the free space at roughly 8 o'clock, just outside Ring 2 and inside Ring 3. A 2 px dashed `PROBLEM` arrow with an `✕` at its midpoint pointing from a small `day-0 FL label` tag to a `later-round spectrum` tag, and immediately beneath it a `FIX` chip (0.26 in filled rounded square, white `✓`) followed by `n_gate_out_of_round` in ANNOTATION mono.

**Right region — the clock column (columns 8–12, x 7.91–12.78 in, 4.87 in wide, ~30 % of the canvas).** Three stacked cards, each **4.87 × 1.42 in**, tops at y = 1.30, 2.86 and 4.42 in (0.14 in vertical gap). Each card is `PANEL` fill, 1 px `RULE` border, with a **3 px left-edge accent bar** in its ring's hue and a **1 px `RULE` leader line** running horizontally from the card's left edge to that ring's **3-o'clock point** — this is the "radial clock annotation per ring". Card contents top to bottom: ring name + unit of repetition in HEAD caps; rate-limiting actor in LABEL; the clock formula or period in ANNOTATION (machine identifiers in JetBrains Mono at the same size); the caveat line in ANNOTATION `INK-2`; and the ALL-CAPS status word bottom-right.

**Bottom strip — `well ⊃ round ⊃ batch` (x 0.55–12.78, y 5.98–6.55 in, ~15 %).** Three left-aligned nested brackets drawn as concentric horizontal square brackets, outermost labelled `well`, then `round`, then `batch`, in `NEUTRAL-1` / `NEUTRAL-2` / `NEUTRAL-3`. To their right, two ANNOTATION lines of guarantee text, then the two footnote lines in ANNOTATION `INK-2`.

**Reading order:** title → centre disc → Ring 1 clockwise from 12 o'clock → escape arrow outward → Ring 2 → escape arrow outward → Ring 3 → gate → bottom strip. The clock column is read in parallel with each ring via its leader line.

**TAKEAWAY strip:** full width from y = 6.65 in, 0.45 in tall, 3 px left rule in `SOFTWARE` `#46618C`, text in HEAD weight 600, `INK`.

**Color & style application**

- **Ring hue = the loop's rate-limiting actor** (§2.4 system register, used as ring and node **strokes** only — never as a data-mark fill, never on an axis). Ring 1 → `INSTRUMENT` `#3A3F45` (the WITec raster is what the band loop waits on). Ring 2 → `HUMAN` `#A8623C` (a re-mount and an operator-confirmed date are what a visit waits on). Ring 3 → `SOFTWARE` `#46618C` (the split choke-point and the model). The hue is **redundantly encoded three ways**: concentric position (rings can never be confused), the ring name printed on its own clock card, and the matching 3 px accent bar on that card. This is what allows `HUMAN` and `SOFTWARE` to coexist despite their similar L*.
- **Line style = build status** (§6.11 semantics, applied to a ring instead of a stripe). Ring 1 and Ring 2: **solid**, 2.5 px and 2.0 px respectively — both are BUILT and merged to main. Ring 3: **dashed `4,3`**, 2.0 px — DESIGNED ONLY. The status word (`BUILT` / `DESIGNED ONLY`) is printed in ANNOTATION caps on each clock card, so line style never carries the meaning alone.
- `PANEL` `#F5F7FA` fill + 1 px `RULE` `#C7CDD6` border — centre disc, node markers, all three clock cards. `PAPER` `#FFFFFF` canvas. No shadows, no gradients, no rounded elevation cards.
- `INK` `#1F2937` — title, node labels, centre-disc headline, gate outline, the gate's `PASS` arm. `INK-2` `#5B6572` — S-numbers, units, caveat lines, footnotes, the two escape arrows and their payload strings, and every `[PLACEHOLDER — presenter to supply]`.
- `PROBLEM` `#C0392B` — **only** the struck-out day-0-label path (dashed, `✕` at midpoint) and the gate's reject arm. `FIX` `#0F766E` — **only** the single `✓ n_gate_out_of_round` chip. They appear once each, on opposite sides of one guard, exactly as §2.5 requires.
- `NEUTRAL-1/2/3` `#DDE1E7` / `#BFC6CF` / `#98A1AC` — the three nested brackets of the bottom strip, separated by **value order**, each directly labelled.
- **No reserved physical or statistical hue appears.** There is no `RAMAN-532`, no `FL1`/`FL2`, no `CELL-EDGE`, no `NUCLEUS`, no `SIG`/`NS` on this canvas — the figure has no spectrum, no cell and no verdict to draw, and keeping the physical register out is what lets the system register own every stroke (§2 register rule).
- **Motifs reused:** dataflow arrow (§6.7, open 30° V-head + payload name in mono) for the escape arrows and the ring arcs; struck-out forbidden path (§6.7) for the stale-label route; fix badge (§6.9); gate/reject diamond (§6.10) with its exact geometry; build-status semantics (§6.11) re-expressed as ring line style.
- **Dark variant:** swap base tokens to the §2.1 dark column and each hue to its dark value — `INSTRUMENT` → `#8B949E`, `HUMAN` → `#D08A62`, `SOFTWARE` → `#7C9BC9`, `PROBLEM` → `#E8695B`, `FIX` → `#31A79D`. Dash patterns, arrowheads, geometry and text identical.

**Annotations & callouts**

- Title: `Three nested loops with three different clocks: band, visit, batch` · tag `PIPELINE` · id `F21`
- Centre disc: `The brightfield image is the fixed reference frame` / `Cell identities and outlines live in image coordinates and never change` / `measured_cell_union() — one cell, one round`
- Ring 1 nodes: `S11 · Place points` · `S12 · Bin to bands` · `S13 · Write band CSV` · `S14 · Set Z, acquire` · `S16 · Merge band`
- Ring 2 nodes: `S— · Re-mount` · `S07 · Re-fit pixel→stage` · `S12 · Re-fit focus surface` · `S— · Append Acquisition` · `S— · New cells only`
- Ring 3 nodes: `S18 · Statistics + model` · `S— · How many more cells?` · `S02 · Design next plate` · `S— · New batch` · `S— · Retrain (LOBO)`
- Escape arrows: `merged per-cell spectra` (Ring 1 → Ring 2) · `round_id · acq_date · batch_id` (Ring 2 → Ring 3)
- Clock card 1: `RING 1 · ONE FOCAL BAND` / `Rate-limiting actor: instrument` / `time_per_spot = integration_s × accumulations` / `total = cells × points_per_cell × time_per_spot` / `Integration time only — excludes stage move, CCD readout, manual refocus` / `Reference scale, untargeted area scan: 5 accumulations × 1 s, 82 × 82 = 6,724 points, ~11 h` / `Targeted run, integration time (s per spot): [PLACEHOLDER — presenter to supply]` / `BUILT`
- Clock card 2: `RING 2 · ONE VISIT` / `Rate-limiting actor: human` / `Re-mount, then re-fit two things only: pixel→stage map, focus surface` / `AcquisitionSession: session_id · acq_date (operator-confirmed) · measured_cell_ids` / `opened_at is audit only, never science` / `Interval between visits (days): [PLACEHOLDER — presenter to supply]` / `BUILT`
- Clock card 3: `RING 3 · ONE BATCH` / `Rate-limiting actor: software, and biology` / `A batch = one physical prep, day, operator run` / `Batches acquired to date (n batches): [PLACEHOLDER — presenter to supply]` / `DESIGNED ONLY — no supervised ML in the shipped app` / `DESIGNED ONLY`
- Gate: `n_batches ≥ 2?` · pass arm `PASS` → `Generalization metric` · reject arm `REJECT → labelled within-batch / optimistic; no fitted asymptote until ≥ 3 batches`
- Guard: `day-0 FL label` · `later-round spectrum` · `✕ An FL gate is valid only for the round its image was taken in` · `✓ n_gate_out_of_round — dropped labels are counted, never silently discarded`
- Bottom strip: `well ⊃ round ⊃ batch — analysis reads the coarsest grouping present` / `Cell-grouping = leakage control. Batch-grouping = generalization estimate. Two different guarantees.`
- Footnote A: `Fourth, degenerate loop, not drawn: one well at a time across a 24-well plate — ≈ 36.3 s per "Open well" (13.2 s load + 23.1 s art rebuild, 1.5 GB session).`
- Footnote B: `Nodes marked S— have no stage number on F19's 18-stage rail yet.`
- Takeaway: `Three nested cycles, not a pipeline — band, visit, batch — and every rule in the data model exists to stop a fast loop's label riding along with a slow loop's spectrum.`

**Deliberately omitted**

- The per-well plate loop as a fourth ring — it is iteration, not a cycle; one footnote carries it.
- The locator inset — §5 exempts F21 because this figure *is* the map.
- The remaining `AcquisitionSession` fields (`coverslip_region`, `focal_band_plan`, `CalibrationRecord`, the interrupted-round sidecar) — one figure, one takeaway.
- The band CSV's contents, serpentine ordering and the ≥ 6-landmark focus-surface gate — they belong to the focal-Z-banding figure, not here.
- Any spectrum, cell glyph, laser spot or micrograph — the physical register would fight the system register on the same canvas (§2).

**Data / assets needed**

Fully schematic — no export, plot or screenshot required. The presenter must supply exactly three numbers, each drawn as `[PLACEHOLDER — presenter to supply]` until then: (1) the integration time per spot and accumulation count actually used for **targeted** runs (the repo only records the untargeted area scan's 5 × 1 s, `configs/config.yaml:24`); (2) the real interval in days between re-acquisition visits, and whether a real return visit has yet been run; (3) the number of batches acquired to date. One further reconciliation, not a number: F19's canonical S1–S18 stage list, to lock every node's S-number and resolve the `S18–S19` conflict noted above. Verification sources already read and confirmed: `src/raman/core/acquisition_session.py`, `src/raman/core/acquisition_time.py`, `src/raman/imaging/focal_bands.py`, `src/raman/targeting/pointlist_export.py:123-150`, `src/raman/targeting/targeting_window.py:1147-1187` and `:1665-1690`, `src/raman/analysis/analysis_ingest.py:194-219`, `docs/superpowers/specs/2026-07-15-ml-tab-design.md:24,111,112,140`, `docs/superpowers/specs/2026-07-14-experiment-plate-architecture-design.md:24,59,73-79`, `docs/research/2026-07-15-lab-summary-challenges-and-approach.md:66-72`, `configs/config.yaml:24,179-184`, `RESEARCH_NOTEBOOK.md:116,417`.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide, white `#FFFFFF`, no shadows or gradients. Title top-left, "Three nested loops with three different clocks: band, visit, batch", 28 pt Inter 600; "PIPELINE" right-aligned same baseline in 13 pt `#5B6572`; "F21" in mono above it. Left half: three concentric clockwise circles centred at x = 4.08 in, y = 3.92 in, radii 0.95 / 1.72 / 2.48 in. Ring 1 solid 2.5 px `#3A3F45`; Ring 2 solid 2 px `#A8623C`; Ring 3 dashed 4,3 at 2 px `#46618C`. Five small square nodes per ring at 72° from 12 o'clock, `#F5F7FA` fill with the ring's stroke, an arrowhead on the arc between each pair, and radial two-line labels outside each node (S-number in mono above, 2–3 words in 16 pt below). A 0.72 in centre disc holds "The brightfield image is the fixed reference frame". Two short `#5B6572` arrows escape outward across the annuli. A `#1F2937`-outlined diamond on Ring 3 reads "n_batches ≥ 2?" with a dashed `#C0392B` reject arm. Right half: three stacked 4.87 × 1.42 in panels with 3 px left accent bars matching each ring hue, joined by hairline leaders to their ring. Bottom: nested grey brackets "well ⊃ round ⊃ batch", then a takeaway strip with a 3 px `#46618C` left rule.

---

### F22 — From a drawn gate to stage coordinates: one planner, eight counted stages

**Section:** Pipeline · **Priority:** core · **Type:** vertical funnel: dot-plot gate at the top, 8 numbered stages each labelled with its PlanSummary counter, terminating in three parallel renderings of one plan object

**Why this figure exists**

The audience has just been shown a dot plot and told a human drags a line on it. The question immediately in their head is: *and then what physically happens?* This figure answers it in one picture — the drag writes a gate config, one pure function consumes it, and micrometre stage coordinates come out the other end. It also pre-empts the arithmetic question every reviewer eventually asks, which is why the cell count in the segmentation panel never matches the number of spectra in the dataset: four separate stages each remove cells, and each removal is counted and reported rather than silent. Without this figure the talk has to hand-wave over a seam that once had three divergent implementations of the same planning logic, and the strongest engineering claim in the app — that the operator's on-screen preview, the written CSV and the JSON provenance manifest are three renderings of the *same* object and therefore cannot disagree — never gets made.

**The one takeaway**

*A drag on the area × fluorescence dot plot becomes stage micrometres through one pure planner in a fixed order — every stage that can drop a cell reports a named count, which is why "N cells segmented" never equals "N spectra acquired".*

**What it must show**

Verified against the repo unless flagged.

- **The gesture.** Explore "cells" mode dot plot, header string `Cell dot plot  (area × fluorescence)`; default axes X = `cell_area`, Y = `fluor` (`src/raman/app/explore_window.py:1082`, `:1392-1393`). X label is `Cell Area (µm²)` when `um_per_px` is calibrated (`area_px × um_per_px²`), else `Cell Area (px²)` (`explore_window.py:1338-1344`). Y label string is literally `Fluorescence: {channel}` (`explore_window.py:777`) — **the app's own label carries no unit**; on the figure write `Fluorescence: [PLACEHOLDER — presenter to supply channel name] (per-cell mean, a.u.)`.
- **The threshold semantics.** `gating.threshold_split` marks `yv > t` POSITIVE, finite `yv <= t` NEGATIVE, and **excludes non-finite (NaN/inf) FL from BOTH groups** (`src/raman/analysis/gating.py:37-51`). Show the NaN cells as a separate off-axis strip, not as low values.
- **The one artifact the drag writes.** `_write_fl_gate_config` persists exactly `{'thresholds': [t], 'groups': [negative, positive]}` keyed by the stable channel id — the same config the WITec export already reads (`explore_window.py:992-1020`). Single-stain workflow: exactly one active FL gate is kept.
- **The planner.** `targeting_export.plan_gated_targets(...) → TargetPlan` — "Pure numpy: no Qt, no app `_state`, no file I/O" (`src/raman/targeting/targeting_export.py:8-10`). Docstring names the canonical order at `:15-23`.
- **The eight stages, in order, with their counter** (`targeting_export.py:15-23`, counters at `:44-59`, computed `:167-233`):
  1. Drop manually-excluded cells (`c['excluded']`) → `n_excluded_manual`; survivors → `n_matched`
  2. Hull clip, `landmarks.cells_inside_hull()` — the calibration trust region → `n_dropped_outside_hull`
  3. FL gate exclusions, `fl_channels.resolve_gates()` → `n_gate_excluded`
  4. Per-group top-N cap, `fl_channels.cap_gate_targets()` → `groups {name: n}`, `n_cells_exported`
  5. N points per cell, centre first, named `{prefix}c{id}_p{k}` → `points_per_cell`, `n_cell_points`
  6. Pixel → stage µm, `registration.apply_similarity` (after dividing by the overview factor) → **no counter** (see below)
  7. Focal tiling, `pointlist_export.assign_focal_tiles()` → `n_tiles`
  8. Blank interleave, `_interleave_cells_and_blanks` → `n_blanks`, `n_total_spectra`
- **Honest correction to the brief's framing:** `PlanSummary` carries 11 counters + a `groups` dict, but they do not map one-per-stage. Stages 1–4 are the four *drop* stages and each reports a count; stage 5 multiplies, 6 transforms (reports nothing — it is guarded instead), 7 splits, 8 adds. Draw it that way; do not label stage 6 with a fake counter.
- **Guard on stage 6:** export is blocked, not counted, when the landmark fit is bad — `export_block_reason` ordering is no calibration → bad RMS → bad leave-one-out (PRESS) → nothing to export (`targeting_export.py:306-339`); threshold `landmark_max_rms_residual_um: 5.0` (`configs/config.yaml`).
- **Decision 1 — the hull-drop confirm.** `export_needs_confirm(summary)` is True whenever `n_dropped_outside_hull > 0`, because dropping cells the operator placed in the scan but outside the fiducial hull "is a silent loss of measurements that must be confirmed before the point list is written" (`targeting_export.py:241-245`).
- **Decision 2 — the seeded visit shuffle.** `order_seed` applies `seeded_shuffle` **between stage 1 and stage 2** (`targeting_export.py:171-172`, rationale `:141-154`; implementation `src/raman/targeting/targeting.py:33-40`). Cells arrive in segmentation-label order, which correlates with size and position, so an interrupted round would otherwise measure a subset biased by exactly the properties under study. Stated limit: with `tile_um > 0` it randomises only *within* a focal tile.
- **The three renderings of one object** (all read `plan.summary`; none recompute):
  - Preview — `format_plan_preview()` (`:342-376`), literal lines `Cells: {n_matched} in scope → {n_dropped_outside_hull} outside hull → {n_cells_exported} exported` and `Total spectra to acquire: {n_total_spectra}`
  - Point list — `pointlist_export.write_pointlist()` → `{base}{suffix}.csv`, WITec Control 6 §9.4: 3 columns `Name, X[µm], Y[µm]`, **no header line** (`src/raman/targeting/pointlist_export.py:1-12`)
  - Manifest — `build_export_manifest()` → `{base}.manifest.json`, schema `raman-witec-export/1`, with `counts` block, `gates`, `fiducials`, `git_commit` (`:379-417`; written at `targeting_acquisition.py:675-687`)
- **Shipped defaults to print once** (`configs/config.yaml:178-189`): `points_per_cell: 5`, `blank_count: 10`, `blank_min_distance_um: 30.0`, `min_cell_area_um2: 40.0`, `focal_tile_um: 0` (single file), `rng_seed: 42`, `centroid_erosion_px: 2`.
- **All cell/point counts on the funnel are `[PLACEHOLDER — presenter to supply]`.** No real N was verifiable for this figure.

**Layout**

13.333 × 7.5 in. Title band, body 1.30–6.55 in, takeaway strip from 6.65 in. An L-shaped read: gesture at top-left, funnel descending on the right, renderings across the bottom.

**Left column (cols 1–4, x 0.55–3.89 in), ~28 % of body area.**
- **A. Dot plot**, y 1.30–3.20 in (3.34 × 1.90 in). `PANEL` fill, 1 px `RULE` border, spines on left and bottom only. X axis `Cell area (µm²)`; Y axis `Fluorescence: <channel> (per-cell mean, a.u.)`. **No numeric ticks** — draw the axis lines with a single ANNOTATION note `axis ranges: [PLACEHOLDER — presenter to supply from a real session]`. ~55 dots, one per cell, scattered with a mild positive area–FL trend. One horizontal threshold line at ≈60 % height with a small square drag handle at its right end. Below the axis, a 0.16 in strip holding 4 hatched marks.
- **B. Gate config chip**, y 3.40–4.20 in. One mono line: `fl['gates'][cid] = {'thresholds': [t], 'groups': ['negative', 'positive']}`, wrapped to two lines, with the caption `the only thing the drag writes`.
- **C. Two guard callouts**, y 4.40–6.10 in, stacked, 0.75 in each: the hull-drop confirm and the seeded shuffle (text in Annotations).

**Right column (cols 5–12, x 4.11–12.78 in), ~55 % of body area.**
- **D. The funnel**, y 1.30–5.55 in — 8 rows at 0.53 in pitch. The whole panel is an architecture layer-block: 4 px `SOFTWARE` left accent bar, heading `targeting_export.plan_gated_targets()` in LABEL mono, subhead `pure numpy · no Qt · no file I/O`, solid `SOFTWARE` BUILD-STATUS stripe along the bottom edge with `BUILT` at bottom-right.
  Each row, left to right: the stage numeral (1–8) in LABEL 500; a horizontal population bar starting at x 5.10 in; then the stage name in LABEL and the module function in ANNOTATION mono beneath it; then, right-aligned at x 12.70 in, the counter name in ANNOTATION mono. The bar narrows monotonically down the rows (a true funnel); the width lost at each of rows 1–4 is drawn as a hatched stub to the right of the surviving bar. Rows 5 and 8 *widen* the bar (points per cell, then blanks) — draw the added width as a lighter segment so the funnel visibly stops being a funnel at stage 5. Row 6 does not change width at all; it carries a small dimension line labelled `µm` instead of a counter. An entry label `n_input` sits above row 1; an exit label `n_total_spectra` below row 8.
- **E. Three renderings**, y 5.75–6.35 in, x 4.11–10.00 in — three equal chips 1.85 in wide, 0.60 in tall, gutter 0.17 in, fed by three short arrows fanning from the funnel exit. Each: 4 px `SOFTWARE` left accent, function name in LABEL mono, one ANNOTATION line beneath.
- **F. Locator inset**, 2.60 × 0.52 in, right edge on the right margin, bottom at 6.55 in. PLAN-phase segments active. Caption `S07–S08 · PLAN` — [PLACEHOLDER — presenter to confirm the exact S-range against F19].

Reading order: A → B → D (top to bottom) → E. One 2 px `INK-2` dataflow arrow runs from B's right edge to row 1 of D, carrying the payload label `gate config`.

**Color & style application**

- Dot plot marks: `FL1` `#2E74D9` **filled disk** = above threshold (positive / stained); `FL1` **open ring**, 1.5 px, no fill = at or below threshold (negative). Fill state carries the split, colour is redundant.
- Non-finite FL marks in the strip below the axis: `EXCLUDED` `#98A1AC` with 45° hatch and an `✕` — the reserved dropped-row encoding.
- Threshold line and its drag handle: `HUMAN` `#A8623C`, 2 px solid. This is the one operator gesture in the figure and it gets the human hue; nothing else on the canvas is `HUMAN`.
- Funnel population bars: `NEUTRAL-2` `#BFC6CF` for surviving cells, `NEUTRAL-1` `#DDE1E7` for the width *added* at stages 5 and 8. Dropped stubs at rows 1–4: `EXCLUDED` `#98A1AC` + 45° hatch. No hue at all in the funnel body — the drops must read in greyscale.
- Panel D accent bar, panel D build-status stripe, and the three chips' accent bars: `SOFTWARE` `#46618C` (pure, Qt-free code — motif 11, architecture layer-block).
- Stage 5 point glyph: three `RAMAN-532` `#17A81A` **open dashed rings** (the "planned target" state from §2.2), drawn small inside a cell glyph stroked 2 px `CELL-EDGE` `#E8B10A` with `BF` `#E9EBEE` fill — motifs 1 and 3, `not to scale`.
- Stage 8 blank glyph: `BLANK` — no fill, `#5B6572` dashed 1.5 px ring.
- Both guard callouts (C): fix badge, 0.26 in `FIX` `#0F766E` rounded square with a white `✓` and the word `GUARD` in ANNOTATION caps. The *consequence* clause inside each callout is the only `PROBLEM` `#C0392B` text on the canvas, one line each, no badge.
- Stage-6 block reason: one line of ANNOTATION in `PROBLEM` `#C0392B`.
- Type/rules: `INK` `#1F2937` for titles, stage numerals, stage names, takeaway; `INK-2` `#5B6572` for module paths, counter names, units, captions; `RULE` `#C7CDD6` hairlines and the row separators in D. All module names, counter names, config keys, format strings and file names in **JetBrains Mono**; everything else **Inter**.
- Takeaway strip left rule: `SOFTWARE` `#46618C`.

**Annotations & callouts**

- Title: `From a drawn gate to stage coordinates: one planner, eight counted stages`
- Section tag: `PIPELINE` · Figure ID: `F22`
- Panel A heading: `Cell dot plot  (area × fluorescence)`
- Panel A axis titles: `Cell area (µm²)` · `Fluorescence: [PLACEHOLDER — presenter to supply channel name] (per-cell mean, a.u.)`
- Panel A note: `axis ranges: [PLACEHOLDER — presenter to supply from a real session]`
- Threshold line label: `threshold t — drag`
- Above/below labels: `> t → positive` · `≤ t → negative`
- NaN strip label: `non-finite FL → in neither group`
- Panel B caption: `the only thing the drag writes`
- Panel D heading: `targeting_export.plan_gated_targets()` / `pure numpy · no Qt · no file I/O` / `BUILT`
- Entry / exit: `n_input` · `n_total_spectra`
- Row 1: `Drop manually excluded` / `c['excluded']` / `n_excluded_manual → n_matched`
- Row 2: `Clip to landmark hull` / `landmarks.cells_inside_hull()` / `n_dropped_outside_hull`
- Row 3: `Apply FL gate exclusions` / `fl_channels.resolve_gates()` / `n_gate_excluded`
- Row 4: `Cap each group to top N` / `fl_channels.cap_gate_targets()` / `n_cells_exported · groups{}`
- Row 5: `5 points per cell, centre first` / `c{id}_p{k}` / `points_per_cell · n_cell_points`
- Row 6: `Pixel → stage µm` / `registration.apply_similarity()` / `no counter — a block instead`
- Row 6 sub-line, `PROBLEM` colour: `blocked if landmark fit RMS > 5.0 µm`
- Row 7: `Split into focal tiles` / `assign_focal_tiles()` / `n_tiles  (default 0 = one file)`
- Row 8: `Interleave 10 blanks` / `_interleave_cells_and_blanks` / `n_blanks · n_total_spectra`
- Callout C1, badge `GUARD`: `Hull drop needs an operator confirm` / `export_needs_confirm() is True whenever n_dropped_outside_hull > 0` / in `PROBLEM`: `otherwise it is a silent loss of measurements`
- Callout C2, badge `GUARD`: `Seeded shuffle of visit order (order_seed)` / `applied between stages 1 and 2` / in `PROBLEM`: `label order tracks size and position — an interrupted round would measure a biased subset` / `limit: with focal tiles, shuffles within a tile only`
- Chip E1: `format_plan_preview()` / `Cells: {n_matched} in scope → {n_dropped_outside_hull} outside hull → {n_cells_exported} exported`
- Chip E2: `write_pointlist()` / `{base}.csv — Name, X[µm], Y[µm], no header (WITec Control 6 §9.4)`
- Chip E3: `build_export_manifest()` / `{base}.manifest.json — schema "raman-witec-export/1"`
- Fan-arrow label above E: `one TargetPlan, rendered three ways — never recomputed`
- Locator caption: `S07–S08 · PLAN`
- Takeaway: `A drag on the dot plot becomes stage micrometres through one pure planner in a fixed order — every stage that can drop a cell reports a named count, which is why "N cells segmented" never equals "N spectra acquired".`

**Deliberately omitted**

- The `combine=True/False` one-file-vs-file-per-group branch — a packaging choice, not a selection stage.
- The `_safe()` label sanitiser and the `{cid}:{group}` → display-name translation — real, but a naming detail below the takeaway.
- The leave-one-out (PRESS) landmark gate — it belongs to the registration figure, not the planner.
- The extremes-of-fluorescence ranking rule inside stage 4 — it changes *which* cells are kept, not *how many*, and needs its own panel.
- The acquisition-time estimate — an honest lower bound, but a different claim.

**Data / assets needed**

- Real funnel counts (`n_input`, `n_excluded_manual`, `n_matched`, `n_dropped_outside_hull`, `n_gate_excluded`, `n_cells_exported`, `n_cell_points`, `n_blanks`, `n_total_spectra`) from one `{base}.manifest.json` sidecar of a real export — the `counts` block is exactly this list. Until supplied, every number renders as `[PLACEHOLDER — presenter to supply]`.
- The FL channel display name and the dot-plot axis ranges from the same session.
- Nothing else: the dot plot may be drawn schematically (mark it `SCHEMATIC — NOT MEASURED` in `INK-2` inside the plot area, with dashed axis-adjacent styling, if real points are not exported).

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide, white `#FFFFFF`, Inter type, machine strings in JetBrains Mono, no shadows or 3D. Title top-left `From a drawn gate to stage coordinates: one planner, eight counted stages`; `PIPELINE` and `F22` top-right in `#5B6572`. Left quarter: a small scatter panel `#F5F7FA` with left/bottom axes only, x `Cell area (µm²)`, y `Fluorescence: <channel> (per-cell mean, a.u.)`, no numeric ticks, ~55 dots — filled `#2E74D9` disks above a 2 px `#A8623C` horizontal threshold line with a drag handle, open `#2E74D9` rings below; a strip under the axis with four grey `#98A1AC` 45°-hatched ✕ marks labelled `non-finite FL → in neither group`. Beneath it a mono line `fl['gates'][cid] = {'thresholds': [t], 'groups': ['negative','positive']}`, then two teal `#0F766E` `GUARD` badges. Right two-thirds: a panel with a 4 px `#46618C` left bar headed `targeting_export.plan_gated_targets()`, containing eight numbered rows, each a grey `#BFC6CF` horizontal bar that narrows at rows 1–4 (lost width drawn as `#98A1AC` 45° hatch) and widens at rows 5 and 8 in `#DDE1E7`; each row carries a stage name, a mono function name, and a right-aligned mono counter name. Three arrows fan from the bottom into three chips with `#46618C` accents. Full-width takeaway strip at the bottom with a 3 px `#46618C` left rule.

---

> **REVISION: MERGE→F35** — Focal banding twice. F35 is the quantified version (bin-centre set-Z, +/-2.0 um guarantee, surface chosen by reproducing real bands) and the direct setup for F92. F23's flow becomes F35's left rail.

### F23 — Focal Z-banding: landmark Z → focus surface → one point list per band → merge

**Section:** Pipeline · **Priority:** supporting · **Type:** left-to-right pipeline diagram, module named per stage, manual operator stage boxed distinctly

**Why this figure exists**

Every targeted Raman dataset in this project was acquired this way, and the method is strange enough that an unexplained mention derails a talk. The audience's question is: *if the sample is tilted and warped over ~9 mm, how did you keep 2,000 cells in focus without per-point autofocus?* The answer has three parts that only a diagram carries — the WITec point list is a 2-D `name, X, Y` file that cannot hold a per-point Z; Topography Correction is a continuous Z-tracking loop that holds the sequencer and is therefore mutually exclusive with the native raster scan; and the COM SDK is blocked by a `GUID_NULL` registration defect, so no automation can drive the run (`docs/superpowers/specs/2026-07-04-focal-z-banding-design.md:16-24`). Without this figure the operator-in-the-loop step looks like sloppiness rather than the only available route, and the reader has no anchor for the module names every later Pipeline figure refers back to.

**The one takeaway**

*The instrument cannot hold a Z per point, so the app plans the fewest fixed-Z scans that keep every cell within ±tolerance of focus by construction.*

**What it must show**

Six stages, left to right, each naming its real pure module. All six are BUILT (verified by reading the modules and their live call sites).

1. **Record landmark focus Z** — `core/landmarks.py` · `landmark_pixel_z_arrays()` (`:191-200`). Each landmark is `{label, pixel[x,y], stage[x,y], z}`; `z` is the WITec software-Z at which a **cell** (not bare substrate) is in focus there (spec `:83-90`, `:205-208`). Operator-supplied input.
2. **Fit focus surface** — `imaging/height_map.py` · `HeightMap.fit_pixel_frame()` (`:96-123`). Interpolating **thin-plate spline** (`scipy.interpolate.RBFInterpolator`, `kernel="thin_plate_spline"`, `smoothing=1.0`, all landmarks, no outlier rejection) once there are `_TPS_MIN_POINTS = 10` landmarks; 4–9 landmarks fall back to an offset+tilt plane (`height_map.py:34, 106-123`). Fit in the **BF-pixel frame**, then presented in stage µm through this visit's similarity via `stage_surface()` (`:174-180`). App gate: `_focus_surface_or_none` refuses to fit below **6** focus-Z landmarks (`targeting/targeting_acquisition.py:315-316`).
3. **Bin cells into Z-bands** — `imaging/focal_bands.py` · `assign_bands(stage_xy, surface, tolerance_um, include_extrapolated=False)` (`:65-99`; call site `targeting_acquisition.py:499`). **Band width = 2 × tolerance; set-Z = the bin centre**, `set_z = z0 + (index + 0.5) × width` (`focal_bands.py:92`) — that is the by-construction guarantee. Returns `BandPlan(bands, predicted_z_um, in_hull, band_width_um, z_min_um, z_max_um, n_raw_bins)`.
4. **Export one point list per band** — `targeting/pointlist_export.py` · `write_point_list_csv()`, driven by `_export_one_band()` (`targeting_acquisition.py:1595-1680`). A 3-column ASCII CSV `name, X (µm), Y (µm)`, no header row; filename `{base}_band_NN_z{±dd.d}.csv`; points serpentine-ordered; that band's blanks appended as `blank_003`; a `{base}.manifest.json` provenance sidecar written alongside (`targeting_acquisition.py:660-690`).
5. **Acquire the band — MANUAL** (the distinctly boxed stage). Per band: Topography Correction **OFF** → dial the objective to that band's set-Z → run the native raster scan on that band's points; **bands acquired in ascending-Z order** to minimise focus-drive backlash (spec `:213-215`). Returns a WITec spectra export whose columns are `{name}--Spectrum--NNN--Spec.Data 1`.
6. **Merge bands → one per-cell dataset** — `session/pointlist_results.py` · `merge_band_results()` (`:92-200`). Asserts a **shared wavenumber axis, never resamples** (`"wavenumber axis mismatch in {path!r}: bands must share one axis"`, `:157-159`); per-cell spectrum = plain **mean over that cell's sub-points**; every sub-point spectrum retained in `point_spectra`; duplicates first-wins and counted. Written to `merged_per_cell_spectra.npz` (`targeting_acquisition.py:2038-2040`).

Two guard badges, on the boxes they belong to:
- On stage 3: **`include_extrapolated=False`** — a cell outside the focus-surface convex hull has only an extrapolated Z, so it is never banded and never exported (`targeting_acquisition.py:489-499`).
- On stage 6: **shared axis or error** — never a silent interpolation.

The join key, printed once under stage 4: `{group}_c{cid}_p{k}` (p0 = the cell centre), blanks `blank_003`. The parser anchors at the end (`c(\d+)_p(\d+)$`), so a group prefix containing `_` still parses (`pointlist_results.py:21-51`).

Real, verified numbers (all from the same well):
- 40 focus landmarks → `kind="tps"`, leave-one-out RMS **0.92 µm**; a plane on the same 40 landmarks gives **1.54 µm** (`RESEARCH_NOTEBOOK.md:1766-1768, 3395-3396`).
- 2026-07-05 collection: **2,051 gated cells in 6 bands** — 323 / 283 / 361 / 345 / 385 / 354 cells (`RESEARCH_NOTEBOOK.md:1755-1757`).
- A 2026-07-16 export of the same well at ±2.0 µm tolerance: **20 bands of 4.0 µm**, **23,468 exported points** (`RESEARCH_NOTEBOOK.md:3388-3392`).
- Worked set-Z: band 09 → `z0 + 9.5 × 4.0 µm ≈ +38.5 µm`, matching the real acquisition "band 09, focal offset z+38.5 µm" (`RESEARCH_NOTEBOOK.md:5849`) and the real filename `pts_band_00_z+2.5.csv` (`:4422`).
- Tolerance is a live spinner, range 0.1–50.0 µm, **default ±1.0 µm** ≈ one depth of field at 50× / 0.55 NA (`targeting/targeting_window.py:1671-1676`; spec decisions table).

**Corrections to the supplied research material — do not draw the old versions:**
- The manifest is **not** `band_manifest.csv`. `pointlist_export.write_band_pointlists()` (which would write all bands plus a `band_manifest.csv` with columns `band,set_z_um,n_points,filename`) has **no call site in `src/` outside tests**. The live app exports **one band per click** via `_export_one_band` and writes a `{base}.manifest.json` sidecar. Draw one-band-at-a-time.
- The surface is **not** a plane and not a quadratic. Both were tried and reverted; the current model is the thin-plate spline restored 2026-07-19.
- The band-path point name carries an explicit underscore after the gate prefix: `{group}_c{cid}_p{k}`.

**Layout**

Canvas 13.333 × 7.5 in. Title band, figure ID `F23` top-right above the section tag `PIPELINE`, takeaway strip at y = 6.65 in with a 3 px `SOFTWARE` left rule.

**Panel A — the stage rail (top, full 12.23 in live width, y 1.35–3.90 in, ≈ 50 % of the body).** Six boxes in one row, each 1.78 in wide × 1.55 in tall, gutter 0.31 in, joined by 2 px `INK-2` dataflow arrows with open 30° V-heads. Each box carries: a 4 px left accent bar; the stage name in LABEL caps; the module basename in LABEL mono; a one-line role in ANNOTATION; and a 4 px BUILD-STATUS stripe along the bottom edge, solid, with `BUILT` in ANNOTATION caps at bottom-right. Immediately under the rail, at y 3.55–3.90, an artifact strip: the literal payload string in ANNOTATION mono, `INK-2`, centred on each arrow. A 1.5 px `HUMAN` input chip sits above box 1, connected by a short vertical arrow. A square bracket spans boxes 4–5 from below, labelled `repeat per band`.

**Panel B — the ±tolerance proof (bottom-left, columns 1–7, ≈ 7.0 in wide × 2.25 in tall, y 4.15–6.40).** A cross-section plot. Y axis = `Focus Z (µm)`, real range **32 to 44**, ticks every **4.0** at 32 / 36 / 40 / 44 — these are band boundaries. X axis = `Transect across the coverslip (schematic)`, no ticks, no numbers. Three horizontal bands drawn as `NEUTRAL-1` fills separated by 1 px `RULE` lines, labelled at the left `band 08`, `band 09`, `band 10`. Across them, a gently undulating dashed `INK-2` curve = the fitted focus surface, carrying the words `SCHEMATIC — NOT MEASURED` in ANNOTATION, `INK-2`. Inside band 09 only: a dashed `INK` horizontal line at Z = 38.5 labelled `Set Z = +38.5 µm — band centre`, and a 0.10 in `NEUTRAL-2` dimension bracket at the right edge labelled `±2.0 µm`. Cells appear as small target rings on the curve: those inside band 09 as **solid** 1.5 px `RAMAN-532` open rings (exported); those in bands 08 and 10 as **dashed** `RAMAN-532` open rings (planned, not this band). No axis spines top or right, no gridlines beyond the four band rules.

**Panel C — the real-well ledger (bottom-right, columns 8–12, ≈ 4.6 in wide × 1.55 in tall, y 4.15–5.70).** `PANEL` fill, 1 px `RULE` border, three flush-left lines at LABEL size with the one number per line at weight 500.

**Locator inset (bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge 0.10 in above the takeaway strip).** 18-segment rail; fill the segments spanning the PLAN → ACQUIRE → RE-JOIN phases in `SOFTWARE` with a 1 px `INK` outline around the active run. Caption `[PLACEHOLDER — presenter to supply exact S-numbers from F19] · PLAN–RE-JOIN`.

Reading order: A left→right, then B, then C.

**Color & style application**

- Boxes 1, 2, 3, 4, 6 — `PANEL` `#F5F7FA` fill, 1 px `RULE` `#C7CDD6` border, 4 px `SOFTWARE` `#46618C` left accent bar, `SOFTWARE` BUILD-STATUS stripe. These are pure, Qt-free modules; the accent says so.
- Box 5 (the manual stage) — `HUMAN` `#A8623C` at 12 % tint fill, **2 px** `HUMAN` border, 4 px `HUMAN` left accent bar, and a 0.10 in `INSTRUMENT` `#3A3F45` strip along its top edge naming the WITec. It is the only 2 px-bordered box and the only tinted fill in the rail — that is how it reads as distinct. `MANUAL` in ANNOTATION caps, +40/1000 letterspacing, `HUMAN`.
- Operator input chip above box 1 — `HUMAN` 1.5 px stroke, no fill.
- Guard badges — `FIX` `#0F766E` filled rounded chips, white `✓`, the word `GUARD` in ANNOTATION caps (motif §6.9).
- Arrows — dataflow only, 2 px `INK-2` `#5B6572`, open 30° V-head, payload string in ANNOTATION mono riding beneath (motif §6.7).
- Panel B target rings — `RAMAN-532` `#17A81A`, solid stroke = exported to the instrument, dashed stroke = planned (motif §2.2 target-point fill states). Bands, tolerance bracket and set-Z line use `NEUTRAL-1` `#DDE1E7`, `NEUTRAL-2` `#BFC6CF` and `INK` `#1F2937` — Z bands are non-semantic categories and get the neutral ladder, never a hue.
- Focus-surface curve — dashed `INK-2`, per the schematic rule (§1.8).
- Takeaway rule — `SOFTWARE` `#46618C`.
- No `FL1`, `FL2`, `NUCLEUS`, `SIG` or `PROBLEM` anywhere; nothing here is a defect or a fluorescence channel.

**Annotations & callouts**

Title: `Focal Z-banding: landmark Z → focus surface → one point list per band → merge`
Section tag: `PIPELINE` · ID: `F23`

Box 1: `RECORD LANDMARK FOCUS Z` / `landmarks.py · landmark_pixel_z_arrays()` / `≥ 6 landmarks with pixel, stage and Z` / `BUILT`
Chip above box 1: `Operator focuses on a CELL — not bare substrate — and reads the WITec software-Z (µm)`
Arrow 1→2: `landmarks[i]["z"] (µm)`

Box 2: `FIT FOCUS SURFACE` / `height_map.py · HeightMap.fit_pixel_frame()` / `Thin-plate spline at ≥ 10 landmarks; plane at 4–9. Fit in the BF-pixel frame.` / `BUILT`
Arrow 2→3: `HeightMap(kind="tps")`

Box 3: `BIN CELLS INTO Z-BANDS` / `focal_bands.py · assign_bands()` / `Band width = 2 × tolerance. Set-Z = the bin centre.` / `BUILT`
Badge on box 3: `✓ GUARD` + `outside the surface hull → never banded, never exported`
Arrow 3→4: `BandPlan`

Box 4: `EXPORT ONE POINT LIST PER BAND` / `pointlist_export.py · write_point_list_csv()` / `name, X (µm), Y (µm) — serpentine order, blanks appended` / `BUILT`
Under box 4: `Join key: {group}_c{cid}_p{k}  ·  p0 = cell centre  ·  blanks blank_003`
Arrow 4→5: `pts_band_09_z+38.5.csv`

Box 5: `ACQUIRE THE BAND` / `MANUAL — operator + WITec` / `Topography Correction OFF → dial the objective to the set-Z → run the native raster scan. Bands in ascending-Z order.` (no build stripe)
Arrow 5→6: `{name}--Spectrum--NNN--Spec.Data 1`

Box 6: `MERGE BANDS → ONE PER-CELL DATASET` / `pointlist_results.py · merge_band_results()` / `Per-cell spectrum = mean over its sub-points; every sub-point kept.` / `BUILT`
Badge on box 6: `✓ GUARD` + `bands must share one wavenumber axis — error, never resample`
Arrow out of box 6: `merged_per_cell_spectra.npz`

Bracket under boxes 4–5: `repeat per band`

Panel B heading: `Set-Z at the bin centre puts every in-band cell within ±tolerance by construction`
Panel B labels: `Focus Z (µm)` · `Transect across the coverslip (schematic)` · `band 08` · `band 09` · `band 10` · `Set Z = +38.5 µm — band centre` · `±2.0 µm` · `SCHEMATIC — NOT MEASURED`

Panel C heading: `On the real well`
Panel C lines:
`40 focus landmarks → thin-plate spline, leave-one-out RMS 0.92 µm (a plane on the same 40: 1.54 µm)`
`2026-07-05 collection: 2,051 gated cells in 6 bands (323 / 283 / 361 / 345 / 385 / 354)`
`Tolerance ±2.0 µm → 4.0 µm bands → 20 bands, 23,468 exported points`

Takeaway strip: `The instrument cannot hold a Z per point, so the app plans the fewest fixed-Z scans that keep every cell within ±tolerance of focus by construction.`

**Deliberately omitted**

- The blank-binning path (`bin_blanks_to_bands`, `band_index_field`) — correct but a second story.
- Band completion / collection status (`band_collection_status`) — belongs to the Problems section, where the z0-fragile band-index bug lives.
- The re-mount / re-acquisition motivation for the pixel frame — one clause in speaker notes, not a stage.
- The nm → rel. 1/cm axis conversion on import — a unit gotcha, not part of the Z logic.
- The acquisition-time estimate — it is integration time only and would invite a wall-clock question this figure cannot answer.

**Data / assets needed**

None for the graphic — every value above is already verified in the repo and is quoted literally in this brief. The presenter must supply only:
1. The exact S-numbers for the locator inset, read off F19.
2. Optional, if a reviewer asks why panel C mixes a 6-band collection with a 20-band export: the band tolerance used at collection on 2026-07-05 is **[PLACEHOLDER — presenter to supply]** — the notebook records 6 bands and 2,051 cells for that run (`RESEARCH_NOTEBOOK.md:1755-1757`) and the ±2.0 µm / 20-band figures from a later re-export of the same well (`:3388-3392`); they are two different tolerance settings, not an inconsistency.

Repo paths behind the figure: `src/raman/core/landmarks.py`, `src/raman/imaging/height_map.py`, `src/raman/imaging/focal_bands.py`, `src/raman/targeting/pointlist_export.py`, `src/raman/targeting/targeting_acquisition.py`, `src/raman/session/pointlist_results.py`, `docs/superpowers/specs/2026-07-04-focal-z-banding-design.md`, `docs/planning/focal_banding_plan.md`, `RESEARCH_NOTEBOOK.md`.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide, white `#FFFFFF`, Inter type, no shadows or 3D. Top-left title "Focal Z-banding: landmark Z → focus surface → one point list per band → merge"; "F23" and "PIPELINE" top-right in grey `#5B6572`. Across the upper half, six equal boxes joined by thin grey `#5B6572` arrows: "RECORD LANDMARK FOCUS Z", "FIT FOCUS SURFACE", "BIN CELLS INTO Z-BANDS", "EXPORT ONE POINT LIST PER BAND", "ACQUIRE THE BAND", "MERGE BANDS → ONE PER-CELL DATASET". Boxes 1–4 and 6 are `#F5F7FA` with a 1 px `#C7CDD6` border, a 4 px blue `#46618C` left bar, a monospace module name inside, and a solid blue bottom stripe labelled "BUILT". Box 5 is visually distinct: 12 %-tint `#A8623C` fill, 2 px `#A8623C` border, dark `#3A3F45` top strip, the word "MANUAL". Arrow labels in small monospace grey: `HeightMap(kind="tps")`, `BandPlan`, `pts_band_09_z+38.5.csv`, `merged_per_cell_spectra.npz`. Lower left, a small chart: y-axis "Focus Z (µm)" ticked 32/36/40/44, three light-grey `#DDE1E7` horizontal bands labelled band 08/09/10, a dashed grey wavy curve marked "SCHEMATIC — NOT MEASURED", small green `#17A81A` open rings on it, and a dashed dark line inside band 09 labelled "Set Z = +38.5 µm — band centre" with a "±2.0 µm" bracket. Bottom strip, bold dark text: "The instrument cannot hold a Z per point, so the app plans the fewest fixed-Z scans that keep every cell within ±tolerance of focus by construction."

---

### F24 — Four coordinate frames and one string: how a laser spot keeps its cell identity

**Section:** Pipeline · **Priority:** core · **Type:** left-to-right chain: four labelled frame boxes with the operation, units and function on each arrow; the literal point-name string shown at every hop; inverse return arrow underneath

**Why this figure exists**

When the talk says "we exported WITec coordinates," the audience has no way to know *which pixel* is meant — the repo actually carries four distinct spatial frames (full-res brightfield pixels, overview pixels, stage micrometres, and the CSV's ASCII text), and each conversion happens in exactly one function. Worse, the chain is currently only reconstructable by opening five modules (`registration.py`, `targeting_export.py`, `pointlist_export.py`, `pointlist_results.py`, `analysis_ingest.py`), so nobody outside the project can audit it. The second half of the question is sharper: the app hands the instrument a text file and gets back a text file, and *nothing physical* connects the two — the join is carried entirely by the point name. Without this figure the strongest claim of the platform ("every spectrum traces to one location in one identified cell") is an assertion; with it, it is a diagram you can check. It also pre-empts the obvious hostile question — "what if a label gets mislabelled?" — by showing the driver's read-back guard refusing to acquire.

**The one takeaway**

*A cell outline in brightfield pixels reaches the WITec stage through one single-definition transform chain — and across the instrument air gap, the only thing carrying identity back is the exported point name `c{id}_p{k}`.*

**What it must show**

- **Frame 1 — Full-resolution brightfield pixels.** Unit `px (full-res BF)`. The segmentation label mask lives here: `pixel value == cell_id`; cell centroid `x, y`, `outline` and `area_px` are all read from it (`src/raman/analysis/analysis_ingest.py:152–170`). `pixel_to_stage` is documented as mapping "a FULL-RES mosaic pixel" (`src/raman/imaging/segment_mosaic.py:406–411`). Points are placed *here*, in the outline's own frame, centre first, by `cell_sampling.points_for_outline(outline, centroid, n)` (`src/raman/imaging/cell_sampling.py:156–167`); `points_per_cell: 5` (`configs/config.yaml:180`).
- **Frame 2 — Overview pixels.** Unit `px (overview)`. Landmark pixels (4-corner calibration), the convex hull, and the similarity fit's source frame live here. Conversion is a plain divide: `pix = [[r[1]/fac, r[2]/fac] …]` (`src/raman/targeting/targeting_export.py:91`). `overview_factor(plan) = max(1, ⌈max(W, H)/6000⌉)` (`src/raman/imaging/stitch_montage.py:459–460`); on the single pre-stitched `.tiff` path the default is `fac = 1.0` (`targeting_export.py:120`).
- **Frame 3 — WITec stage micrometres.** Unit `µm (stage)`. Produced by `apply_similarity` (`src/raman/imaging/registration.py:114–120`): forward map `w = a·mirror(z) + b` in complex form, mirror = `_apply_flip` applied on the **source** side. Axis-order trap, stated explicitly: `regionprops` returns `(row, col) = (y, x)` while `Similarity` expects `(x, y)`; the swap is applied before the call (`src/raman/targeting/targeting.py:13–17, 172–174`).
- **Frame 4 — WITec Control 6 import CSV.** Unit `µm, ASCII text`. Three columns `Name, X[µm], Y[µm]`; **no header line**; name restricted to `[A-Za-z0-9_]` by `sanitize_name()`; `encoding='ascii'`; `decimal_places = 4` → `0.0001 µm = 0.1 nm` (`src/raman/targeting/pointlist_export.py:1–13, 76–98`).
- **RMS gate on the fit.** Export is blocked when the landmark fit RMS exceeds `landmark_max_rms_residual_um: 5.0` (`configs/config.yaml:163`); literal warning text: `⚠ Fit RMS {…} µm exceeds 5.0 µm — export blocked; recheck a landmark/coordinate.` (`targeting_export.py:373–375`).
- **The string, shown literally at every hop.** Minted `f"{prefix}c{cid}_p{k}"`, centre first (`targeting_export.py:88`; same construction in `targeting_acquisition.py:1645`); with an FL-gate group the prefix is `{gate}_` → `{gate}_c{id}_p{k}` (`targeting_acquisition.py:1598`). CSV row → instrument `SampleName` → returned column label `c{id}_p{k}--Spectrum--NNN--Spec.Data 1`, suffix stripped by `_SPEC_SUFFIX_RE = --Spectrum--.*$` (`pointlist_results.py:205–210, 306–315`) → `ParsedName(kind, cell_id, sub_point, group)`.
- **The instrument guard.** `witec_driver.acquire()` sets `SampleName`, **reads it back**, and raises `AcquisitionLabelError` on mismatch rather than acquire a possibly-mislabelled point; the docstring states "the label is the ONLY key joining an acquired spectrum back to its cell" (`src/raman/targeting/witec_driver.py:22–30, 101–125`). If the label cannot be *read back at all*, it logs `PROCEEDING UNVERIFIED` and continues.
- **The return path — both inverses.** Identity: `parse_point_name()` on `_CELL_RE = re.compile(r"c(\d+)_p(\d+)$")` — anchored at the end so a group prefix containing `_` still parses (`pointlist_results.py:21, 26–51`). Geometry: `apply_inverse_similarity()` — `z = (w − b)/a` then the **same** `_apply_flip`, exact by construction (`registration.py:123–139`).
- **Where it lands.** Per-cell spectrum = plain mean over that cell's sub-points; every individual point spectrum is retained in `point_spectra` (`pointlist_results.py:160–191`). Join choke-point: `keep = in_present & ~is_excluded`; a **committed** well with `n_unmatched > 0` raises `DataModelError` instead of silently dropping orphaned spectra (`analysis_ingest.py:95–112`).
- **The counter-example (one struck chip).** The legacy mosaic export named points `cell{id}` with no underscore, which the parser cannot match — the coverage view reported zero measured cells and "export remaining targets" re-exported already-measured cells (`RESEARCH_NOTEBOOK.md:4535–4537`; `targeting_acquisition.py:2210`).
- **Footer facts.** 10 blanks per session, named `blank_{i:03d}`, ≥ 30 µm from any cell centroid (`configs/config.yaml:179, 184`; `targeting.py:206–213`). Detector: 1024 spectral channels (`configs/config.yaml:31`). Laser spot Ø ≈ 1.3 µm (1.22·λ/NA, `configs/config.yaml:197`).

**Layout**

Single panel, 13.333 × 7.5 in. Body y = 1.30–6.55, live x = 0.55–12.78. Five horizontal bands, read top-to-bottom.

1. **Arrow-label band, y 1.30–1.95.** Three 3-line ANNOTATION stacks (operation / units / function), each centred over its arrow gap. Nothing else in this band.
2. **Frame row, y 1.95–3.20 (boxes 1.25 in tall, ≈ 24 % of the canvas).** Four boxes: **F1** x 0.55–2.70, **F2** 3.15–5.05, **F3** 5.50–7.55, **F4** 8.00–10.05. Dataflow arrows at y = 2.58 across the 0.45-in gaps. A dashed vertical **air-gap rule** at x = 10.35, full body height, labelled `instrument air gap` vertically in ANNOTATION. Right of it, an INSTRUMENT-tinted lane band x 10.65–12.78 (no box border) = the WITec side. F1 carries a 0.55-in thumbnail: one cell glyph with five laser-spot disks, the centre one tagged `p0`.
3. **String rail, y 3.45–4.55 (≈ 21 %).** A full-width `PANEL` strip holding five mono chips, each x-aligned under the frame that owns it: A under F1/F2 (`c{id}_p{k}`, with the struck `cell{id}` sibling directly beneath it), B under F4 (CSV row), C at the air gap, D and E inside the instrument lane, stacked. Chip D wraps to two lines.
4. **Gate diamond, centred at (10.35, 4.00), 0.55 in across**, straddling the air-gap rule inside the rail. Pass arm exits right (solid `INK`, `PASS → acquire`); reject arm exits down (dashed `PROBLEM`, `REJECT → AcquisitionLabelError`).
5. **Return lane, y 4.85–5.60 (≈ 14 %).** One full-width right→left arrow from x 12.78 to 0.90, with two labels riding it (identity inverse on the right half, geometry inverse on the left half) and a terminal label at its head under F1.
6. **Footer notes, y 5.70–6.20, x 0.55–10.00**, two ANNOTATION lines. **Locator inset** bottom-right, 2.60 × 0.52 in, right edge 12.78, bottom edge 6.55. **Takeaway strip** from y 6.65.

Reading order: labels → frames → string rail → gate → return lane. No plot axes; this is a schematic.

**Color & style application**

- `PANEL` `#F5F7FA` fill + 1 px `RULE` `#C7CDD6` border on all four frame boxes; 4 px left accent bar `SOFTWARE` `#46618C` on F1–F3 (pure, Qt-free modules) and `INSTRUMENT` `#3A3F45` on F4 (the handoff artifact).
- Instrument lane band right of the air gap: `INSTRUMENT` at 12 % tint, 3 px `INSTRUMENT` left accent, lane name `INSTRUMENT` in LABEL caps.
- Forward arrows: dataflow motif (§6.7) — 2 px `INK-2` `#5B6572`, open 30° V-head, artifact name in ANNOTATION mono riding the arrow.
- Return lane arrow: 2 px `FIX` `#0F766E` — the licensed arrow use of `FIX`, because this is the choke-point that closes the join. No `FIX` chip elsewhere in the figure, and no `NUCLEUS` cyan anywhere, so the two never collide.
- Gate diamond: `GATE` — `INK` `#1F2937` outline, `PANEL` fill. Reject arm dashed `PROBLEM` `#C0392B` with a `✕` at its midpoint.
- Struck legacy chip `cell{id}`: `PROBLEM` 1.5 px dashed outline, no fill, `✕` overlay — the only other crimson.
- F1 thumbnail: cell glyph (§6.1) 2 px `CELL-EDGE` `#E8B10A` stroke, `BF` fill `#E9EBEE`; five laser-spot glyphs (§6.3) as filled `RAMAN-532` `#17A81A` disks with a 1 px `PAPER` halo, annotated `not to scale`. This is the only physical-register content, and it lives inside a thumbnail, as §2 requires.
- All type Inter; every machine string (`c{id}_p{k}`, `apply_similarity`, `pointlist_export.py`, `Name,X[µm],Y[µm]`, the regex) in JetBrains Mono at the same size as its step.
- Takeaway strip left rule: `SOFTWARE` `#46618C`.

**Annotations & callouts**

- Title: `Four coordinate frames and one string: how a laser spot keeps its cell identity` · section tag `PIPELINE` · id `F24`.
- Box heads: `1 · Full-resolution brightfield pixels` / `2 · Overview pixels` / `3 · WITec stage micrometres` / `4 · WITec Control 6 import CSV`.
- Box units: `px (full-res BF)` · `px (overview)` · `µm (stage)` · `µm, ASCII text`.
- Box bodies: F1 `label mask: pixel value == cell_id · centroid x, y · outline · area_px` and `5 points/cell, centre first — points_for_outline()`. F2 `landmark pixels · convex hull · the fit's source frame` and `factor = 1 on the single pre-stitched .tiff path`. F3 `axis-order trap: regionprops gives (row, col); Similarity wants (x, y) — swapped explicitly`. F4 `Name,X[µm],Y[µm] · no header line · [A-Za-z0-9_] only · 4 dp = 0.0001 µm = 0.1 nm`.
- Arrow 1 stack: `÷ overview_factor` / `px (full-res) → px (overview)` / `targeting_export.py:91`.
- Arrow 2 stack: `apply_similarity  w = a·mirror(z) + b` / `px (overview) → µm (stage)` / `registration.py:114`.
- Arrow 3 stack: `write_point_list_csv` / `µm → ASCII text, 4 dp` / `pointlist_export.py:76`.
- Under arrow 2, in `PROBLEM`: `blocked if fit RMS > 5.0 µm (config.yaml:163)`.
- String-rail label at far left: `THE NAME` in LABEL caps, letterspaced.
- Chips: `c{id}_p{k}` (sub-label `minted centre-first; gated: {gate}_c{id}_p{k}`) · struck sibling `cell{id}` with sub-label `legacy mosaic name — never parses` · `c{id}_p{k},X,Y` · `SampleName = c{id}_p{k}` · `c{id}_p{k}--Spectrum--NNN--Spec.Data 1` (sub-label `--Spectrum--.*$ stripped`) · `ParsedName(kind, cell_id, sub_point, group)`.
- Gate diamond text: `label read back == label set?` · pass `PASS → acquire` · reject `REJECT → AcquisitionLabelError · refuses rather than mislabel`.
- Return-lane labels: right half `parse_point_name() — _CELL_RE = c(\d+)_p(\d+)$, anchored so a gate prefix with '_' still parses`; left half `apply_inverse_similarity() — z = (w − b)/a, then the SAME _apply_flip, × factor → full-res px`; terminal `re-joined: per-cell spectrum = mean over sub-points; a committed well with n_unmatched > 0 raises DataModelError`.
- Footer line 1: `5 points/cell (config.yaml:180) · 10 blanks/session named blank_{i:03d}, ≥ 30 µm from any cell centroid (config.yaml:179, 184) · 1024 spectral channels (config.yaml:31)`.
- Footer line 2: `Laser spot Ø ≈ 1.3 µm (1.22·λ/NA, config.yaml:197) · λ = 532 nm`.
- Locator caption: `[PLACEHOLDER — presenter to supply S-range] · REGISTER–RE-JOIN`.
- Takeaway: `A cell outline in brightfield pixels reaches the WITec stage through one single-definition transform chain — across the air gap, only the point name c{id}_p{k} carries identity back.`

**Deliberately omitted**

- The `--Spectrum--NNN` numbering scheme — the suffix is discarded, so its structure is noise.
- Focal tiling / band splitting and the `{suffix}_tile_c{cc}_r{rr}` file names — a separate concern (focal Z), not identity.
- The nm → Raman-shift conversion `1e7·(1/532 − 1/λ)` — an axis detail, not part of the identity chain.
- The blank-point path shown as its own lane — blanks carry no cell id; one footer line covers them.
- The `Similarity` least-squares fit itself (`lstsq`, N ≥ 3 over-determined) — belongs to the registration figure.

**Data / assets needed**

Fully schematic — no measured values required. Optional, and preferred if available: (a) one real line pasted from a WITec import CSV written by `src/raman/targeting/pointlist_export.py` (name + two µm values) to instantiate chip B; (b) one real column label from a WITec spectra export to instantiate chip D. Both would come from the presenter's own acquisition output, which is **not** tracked in the repo (the repo backs up source only). If neither is supplied, leave the `{id}` / `{k}` / `NNN` template form as drawn — it is the literal code string. The locator inset's S-range must be filled in from F19's stage numbering; until then it stays as the placeholder text.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in schematic on white `#FFFFFF`, Inter type, machine strings in JetBrains Mono, no shadows or 3D. Title top-left: "Four coordinate frames and one string: how a laser spot keeps its cell identity"; right-aligned tag "PIPELINE"; "F24" above it in grey `#5B6572`. Across the middle-upper area place four equal light-grey `#F5F7FA` boxes with 1 px `#C7CDD6` borders and 4 px left accent bars (first three `#46618C`, fourth `#3A3F45`), headed "1 · Full-resolution brightfield pixels (px)", "2 · Overview pixels (px)", "3 · WITec stage micrometres (µm)", "4 · WITec Control 6 import CSV (µm, ASCII)". Connect them with 2 px grey `#5B6572` open-headed arrows; above each arrow stack three small lines: "÷ overview_factor", "apply_similarity  w = a·mirror(z) + b", "write_point_list_csv", each with its unit change and source file. Box 1 holds a small yellow-outlined `#E8B10A` cell blob with five green `#17A81A` dots. After box 4 draw a dashed vertical "instrument air gap" rule and a dark-grey tinted lane. Beneath, a horizontal rail of mono chips reading `c{id}_p{k}` → `c{id}_p{k},X,Y` → `SampleName = c{id}_p{k}` → `c{id}_p{k}--Spectrum--NNN--Spec.Data 1` → `ParsedName(kind, cell_id, sub_point, group)`, with a crossed-out red `#C0392B` chip `cell{id}` labelled "legacy — never parses". On the air gap sits a diamond "label read back == label set?" with a solid pass arrow right and a dashed red reject arrow down labelled "AcquisitionLabelError". Under everything, one full-width teal `#0F766E` right-to-left arrow labelled "parse_point_name()" and "apply_inverse_similarity(): z = (w − b)/a".

---

> **REVISION: MERGE→F36** — F25 is F36 without the numbers. Keep the quantified one (1024 to 668 channels; 1,489 of 4.49 M points despiked).

### F25 — What we do to a spectrum — and the two per-cell layers it produces

**Section:** Pipeline · **Priority:** core · **Type:** stacked waterfall of the five stages on one real spectrum (baseline overplotted dashed), plus a branch inset overlaying the per-cell curve on the mean of the per-point curves

**Why this figure exists**
Every quantitative claim in this project — the permutation tests, the two-band scatter, the ML target — is computed on the *preprocessed* spectrum, and no figure anywhere shows what the preprocessor actually does to a real curve. A Raman audience will ask two questions in the first thirty seconds of any spectral slide: "what does a raw single-cell spectrum from your instrument look like?" and "what did you do to it before you tested anything?" Without this figure the answer is a bullet list of six words (`despike → crop → baseline → denoise → normalize`) that hides the two decisions that actually matter: crop runs *before* despike, because the discarded Rayleigh/notch edge is a structural step that dominates the Whitaker–Hayes modified-z statistic and would cause "most points [to] get flagged as spikes" (`src/raman/imaging/preprocess.py:13-17`); and the measured blank is subtracted before any of it. The figure also settles a question every dataset re-user hits: there are **two** legitimate per-cell spectra in this dataset, they are not equal, and both are stored.

**The one takeaway**
*Five deterministic stages turn a raw single-cell spectrum into a unit-norm residual — and because baseline subtraction and L2 normalisation are non-linear, the stored per-cell curve is not the mean of its per-point curves, so both layers are kept from one fitted preprocessor.*

**What it must show**

Panel A — the waterfall (all parameters verified in `src/raman/imaging/preprocess.py` and `configs/config.yaml:52-76`):

- Six traces of **one real single-cell spectrum**: the raw input plus the output of each of the five stages.
- **Native input axis:** 1024 detector channels spanning −326.475 to 3810.371 cm⁻¹, median step 3.988 cm⁻¹ (`data/interim/huh7_singlecell_5_26_26/ingest_log.yaml`). Header strings, verbatim: `XAxisUnit: rel. 1/cm`, `DataUnit: CCD cts`.
- **Stage ① CROP** — `crop_range: [370.0, 3100.0]` cm⁻¹; the realised kept axis on this dataset is **373.231 – 3097.402 cm⁻¹, 1024 → 668 channels** (`preprocess.py:96`; `configs/config.yaml:60`; realised values from `data/processed/huh7_singlecell_5_26_26/preprocess_log.yaml`).
- **Stage ② DESPIKE** — Whitaker–Hayes on the *cropped* axis; `despike_threshold: 7.0` (|modified z| on the differentiated spectrum), `despike_window: 4` points ≈ ±16 cm⁻¹ (`preprocess.py:52-75`; `configs/config.yaml:54-56`). Mark every replaced point on the trace.
- **Stage ③ BASELINE** — arPLS (pybaselines), `baseline_lam: 1.0e6`, fitted and subtracted per spectrum as `Xb[i] = Xc[i] − baseline` (`preprocess.py:187, 219-224`). The fitted baseline is **overplotted dashed on the stage-② curve**, in the stage-③ row.
- **Stage ④ DENOISE** — Savitzky–Golay `sg_window: 9`, `sg_polyorder: 3`; 9 points ≈ 36 cm⁻¹ at this step size (`preprocess.py:230-231`; `configs/config.yaml:71-72`).
- **Stage ⑤ NORMALIZE** — per-spectrum L2, `norms[norms == 0] = 1.0` guard (`preprocess.py:236-239`).
- **The order callout:** the module docstring documents the literature order `despike → crop → baseline → denoise → normalize` (`preprocess.py:10-11`) but `transform()` executes **crop → despike → …** (`preprocess.py:205-212`, comment: *"crop FIRST (drop Rayleigh edge so despike sees real data)"*). Show the counterfactual as a struck-out path.
- **Real run provenance for the pilot map:** input `[6724, 1024]` → output `[6724, 668]`; despike replaced **1489 points across 674 of 6724 pixels** (mean 0.221/pixel, max 9); `timing_seconds: 10.78`; `roundtrip_identical: true` (`data/processed/huh7_singlecell_5_26_26/preprocess_log.yaml`).
- ⚠ **Art-direction consequence of that number:** only ~10 % of pixels carry any flagged spike, so the example spectrum **must be chosen from the 674 that do**, or the despike row is a visual no-op. Do not draw a spike that is not in the data.

Panel B — the branch (verified in `src/raman/analysis/analysis_ingest.py`):

- **Shared upstream:** the merge stores every sub-point spectrum and forms the per-cell raw mean as a plain mean over sub-points (`src/raman/session/pointlist_results.py:189`). Default `points_per_cell: 5` (`configs/config.yaml:180`), names `c{cell_id}_p{k}`, p0 = centre.
- **Blank subtraction, before preprocessing, same vector for both layers:** `means_raw = _bg.subtract_background(means_raw, background)` (`analysis_ingest.py:129`) and `stack = _bg.subtract_background(stack, background)` on each point stack (`:185`). The blank is a **measured** mean over the acquisition's blank points — "a correction distinct from, and complementary to, the preprocessor's mathematical baseline" (`src/raman/imaging/background.py:1-8`). A wrong-length background raises `ValueError`, never mis-subtracts silently (`background.py:83-85`).
- ⚠ **Correction to the brief's premise — "per round, never pooled" is only half true today.** The per-round *policy* is real and is enforced where a round is folded into the session: `round_backgrounds[rid] = mean_blank_spectrum(union.point_spectra, union.blank_round, rid)`, and a round with no blanks of its own records **nothing** rather than borrowing a neighbour's, because borrowing would "manufactur[e] a between-round difference out of the correction itself, along the exact axis (storage time) the study is measuring" (`src/raman/session/session_io.py:299-303`; `background.py:24-35`). But the analysis choke-point currently subtracts the **pooled** blank mean: `background = _bg.mean_blank_spectrum(point_spectra) if recipe.background_on else None` — no round argument (`analysis_ingest.py:81`). On a single-round well these are the same vector. Draw the blank chip as "measured blank, subtracted before preprocessing" and put the per-round scoping in the speaker notes, not on the slide.
- **Per-cell layer:** `proc = preprocessor.fit_transform(means_raw, wavenumbers)` — `fit()` is what sets the crop / kept indices (`analysis_ingest.py:149`).
- **Per-point layer:** the **same fitted instance**, `proc_pts = preprocessor.transform(stack)`, "so both share crop + params" (`analysis_ingest.py:146-147, 190`). Stored as `{cell_id: {sub_index: spectrum}}`.
- **The non-equality, quoted:** "Because preprocessing is non-linear (baseline/normalization), the mean of the per-point curves need not equal the per-cell curve; both are legitimate, from one pipeline, and downstream statistics must treat them as such" (`RESEARCH_NOTEBOOK.md:10172-10177`).
- **Both RAW layers are also first-class:** `spectra_raw` and `point_spectra_raw`, background-subtracted but pre-preprocessing, retained on `wn_raw` (the native uncropped axis) so the model layer can vary preprocessing independently (`analysis_ingest.py:130-133, 173-191, 216-217`; `src/raman/session/raman_dataset.py:57-59`).
- **Real scale of the point layer** on the validated session: **5239 points total** across the well, and in the nuclear-vs-cytoplasm split **259 paired cells, 400 nuclear vs 4839 cytoplasm points** (`RESEARCH_NOTEBOOK.md:1265-1266, 4176`).
- **Not verifiable, must be a placeholder:** the size of the gap between the two curves in the inset (max |Δ| in L2 units) → `[PLACEHOLDER — presenter to supply]`.

**Layout**

Canvas 13.333 × 7.5 in. TITLE band 0.45–1.20 in; BODY 1.30–5.95 in; locator inset 6.03–6.55 in; TAKEAWAY strip from 6.65 in. Column split **7 + 5** (Panel A ≈ 58 % of body width, Panel B ≈ 42 %), 0.30 in gutter.

**Panel A (left, columns 1–7, x ≈ 0.55–7.30 in) — the waterfall.**
Six mini-axes stacked, each 0.72 in tall with a 0.05 in gap, all sharing **one x-axis** drawn once at the bottom.

- x-axis: `Raman shift (cm⁻¹)`, range **−330 to 3820** (the full native axis), ticks at **0, 1000, 2000, 3000** only. Two 1 px `RULE` dashed vertical crop boundaries at **370** and **3100**, labelled once at the top of the stack.
- The two regions outside the crop window (−330→370 and 3100→3820) are filled `NEUTRAL-1` with a 45° `NEUTRAL-3` hatch, running the full height of the stack, labelled once on the left region: `dropped by crop`. Rows ②–⑥ simply have no data there — the crop reads as literal whitespace.
- y-axes: no box, no top/right spine, exactly **two ticks per row (0 and that row's max)**, values read from the export (see Data / assets). Units live in the row chip, not on a y-title.
- Row order top→bottom, each with a right-aligned ANNOTATION-caps chip:
  1. `RAW · 1024 ch · CCD counts`
  2. `① CROP · 370–3100 cm⁻¹ · 1024 → 668 ch`
  3. `② DESPIKE · Whitaker–Hayes, |z| > 7, ±4 pts`
  4. `③ arPLS BASELINE · λ = 1e6 · subtracted`
  5. `④ SAVITZKY–GOLAY · window 9, order 3`
  6. `⑤ L2 NORMALISE · unitless`
- Row 4 is the only row carrying two curves: the stage-② input (thin) with the **fitted baseline overplotted dashed**, and the subtracted result. Label them in place: `estimated baseline (arPLS)` on the dashed line, `baseline-subtracted` on the result.
- Row 3 marks each replaced point with a small open ring on the trace and one direct label: `2 points replaced` `[PLACEHOLDER — presenter to supply the count for this spectrum]`.
- **Order callout**, sitting in the gap between rows 2 and 3 at the left: a PROBLEM badge with a struck-out dashed arrow pointing *up* (despike-before-crop) and one line of text.

**Panel B (right, columns 8–12, x ≈ 7.60–12.78 in) — the branch.**
Two stacked blocks.

- **Top block (y 1.30–3.60 in), the branch schematic.** Left edge: a stack of 5 short green sparklines labelled `5 raw point spectra · c{id}_p0…p4`. One dataflow arrow into a chip `− measured blank`. Then the split into two lanes:
  - upper lane: `mean over sub-points` → `fit_transform()` → box `art["spectra"][i]` · `PER-CELL LAYER`
  - lower lane: `transform() each` → box `art["point_spectra"][id][k]` · `PER-POINT LAYER`
  - A vertical brace joining the two `…form()` steps to a single FIX chip: `✓ ONE FITTED PREPROCESSOR — same crop, same axis`.
- **Bottom block (y 3.90–5.95 in), the overlay inset.** A single plot, `PANEL` fill, 1 px `RULE` border.
  - x: `Raman shift (cm⁻¹)`, **370–3100**, ticks 500 / 1500 / 2500.
  - y: `Intensity (L2-normalised, unitless)`, two ticks (0 and max, from the export).
  - Two curves only: the stored per-cell curve (solid) and the mean of that cell's 5 per-point curves (dashed). One leader line at the widest divergence: `max |Δ| = [PLACEHOLDER — presenter to supply] (L2 units)`.

**Locator inset:** bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at 6.55 in. 18 segments, six phase groups `BENCH · REGISTER · PLAN · ACQUIRE · RE-JOIN · MODEL`; the active run is inside **RE-JOIN** (preprocessing happens at the analysis-ingest choke-point, after acquisition and merge). Caption: `S## · RE-JOIN`, where `S##` is `[PLACEHOLDER — presenter to supply]` until reconciled with the F19 master rail.

**Reading order:** Panel A top row → down the waterfall → Panel B schematic → Panel B inset → takeaway strip.

**Color & style application**

- `RAMAN-532` `#17A81A` — every spectrum trace in both panels, and the 5 input sparklines. This is the licensed reserved use (these *are* Raman spectra). 1.5 px solid; 2 px for the per-cell curve in the inset.
- `INK-2` `#5B6572` **dashed 4,3** — the two *derived, not stored* curves: the fitted arPLS baseline in row 4, and the mean-of-per-point-curves in the inset. One rule used twice: green solid = a stored spectrum; grey dashed = a derived curve that is not a stored layer. State this in the inset label rather than a legend.
- `NEUTRAL-1` `#DDE1E7` fill + 45° `NEUTRAL-3` `#98A1AC` hatch — the wavenumber regions dropped by the crop. Hatch at 45° is the deck's "dropped" encoding; no `✕` overlay, because the object is an axis region, not a cell.
- `RULE` `#C7CDD6` — the two crop-boundary verticals, the panel border on the inset, the row separators.
- `PROBLEM` `#C0392B` — the order callout only: a 0.26 in problem badge with `!`, plus a 2 px dashed arrow with a `✕` at its midpoint. Crimson never appears as a same-shape sibling of a green trace, so the green/crimson deuteranopia pair is safe.
- `FIX` `#0F766E` — one filled chip with a white `✓`: the shared fitted preprocessor. `NUCLEUS` cyan does not appear in this figure, so there is no confusion risk.
- `INK` `#1F2937` — title, axis line, tick labels, takeaway text. `INK-2` — units, chips, annotations.
- Takeaway strip: 3 px left rule in `RAMAN-532` `#17A81A` (the figure's dominant semantic colour).
- **Motifs reused:** spectrum sparkline (§6.4) for the five raw point inputs; dataflow arrow (§6.7, 2 px solid `INK-2`, open 30° V-head, artifact name in JetBrains Mono riding the arrow) for every hop in Panel B; struck-out forbidden path (§6.7) for the order callout; problem badge (§6.8) and fix badge (§6.9).
- **Type:** Inter throughout; `JetBrains Mono` for the literal machine strings only — `crop_range`, `fit_transform()`, `transform()`, `art["spectra"]`, `art["point_spectra"]`, `c{id}_p0`, `preprocess.py`, `analysis_ingest.py`. Both variants exported per §8; hues unchanged, only lightened.

**Annotations & callouts**

- Title: `What we do to a spectrum — and the two per-cell layers it produces`
- Section tag (right, ANNOTATION caps): `PIPELINE` · Figure ID (mono, above it): `F25`
- Panel labels: `A`, `B`
- Panel A heading: `One real Huh7 spectrum, five stages`
- Row chips (right-aligned, ANNOTATION caps): `RAW · 1024 ch · CCD counts` / `① CROP · 370–3100 cm⁻¹ · 1024 → 668 ch` / `② DESPIKE · Whitaker–Hayes, |z| > 7, ±4 pts` / `③ arPLS BASELINE · λ = 1e6 · subtracted` / `④ SAVITZKY–GOLAY · window 9, order 3` / `⑤ L2 NORMALISE · unitless`
- Crop boundary labels: `370` and `3100` · hatched region label: `dropped by crop`
- Row 4 in-place labels: `estimated baseline (arPLS)` · `baseline-subtracted`
- Order callout: badge `!` then `Crop runs BEFORE despike` and beneath, ANNOTATION in `PROBLEM`: `despike first → the Rayleigh wall dominates the modified-z → most points flagged as spikes` (`preprocess.py:13-17`)
- x-axis title: `Raman shift (cm⁻¹)`
- Panel B heading: `One fitted preprocessor, two stored layers`
- Panel B flow labels: `5 raw point spectra · c{id}_p0…p4` → `− measured blank` → `mean over sub-points` / `transform() each` → `art["spectra"][i]` · `PER-CELL LAYER` / `art["point_spectra"][id][k]` · `PER-POINT LAYER`
- FIX chip: `✓ ONE FITTED PREPROCESSOR — same crop, same axis`
- Inset in-place curve labels: `per-cell layer  preprocess(mean of points)` (green, solid) and `mean of the per-point curves — not stored` (grey, dashed)
- Inset callout: `max |Δ| = [PLACEHOLDER — presenter to supply] (L2 units)`
- Provenance line, ANNOTATION `INK-2`, bottom-left of Panel A: `Huh7, 532 nm · params from configs/config.yaml:52-76 · pilot run 6724 × 1024 → 6724 × 668, roundtrip identical`
- Locator caption: `S## · RE-JOIN` (`S##` = `[PLACEHOLDER — presenter to supply]`)
- Takeaway strip: `Five deterministic stages make a unit-norm residual — and because two of them are non-linear, the per-cell curve is not the mean of the per-point curves.`

**Deliberately omitted**

- Per-round blank scoping and `round_backgrounds` — real and important, but a second takeaway; speaker notes.
- The `spectra_raw` / `point_spectra_raw` RAW layers — they would double the branch to four outputs and blow the object budget.
- The `n_unmatched` / exclusion / committed-well guards at the same choke-point — that is F-provenance territory, not preprocessing.
- The alternative baseline methods (`airpls`, `asls`, `aspls`, `imodpoly`, `modpoly`) and their parameters — only arPLS is used.
- Compute cost of the split (~7,300 arPLS solves; 23,091 ms cross-well rebuild, `RESEARCH_NOTEBOOK.md:114, 126`) — an engineering figure, not a methods one.

**Data / assets needed**

`data/` is not tracked in git (the repo backs up source only) — all of these live on the presenter's machine.

1. **Panel A traces.** A short export script that loads `data/interim/huh7_singlecell_5_26_26/spectra.npz` (raw cube 6724 × 1024 + the native wavenumber axis) and `data/processed/huh7_singlecell_5_26_26/preprocessor.joblib`, then re-runs the five stages on **one pixel chosen from the 674 that have `despike` flags**, saving: the raw trace, the cropped trace, the despiked trace + the indices of replaced points, the fitted baseline vector (`RamanPreprocessor._baseline_one`), the baseline-subtracted trace, the SG trace, and the final L2 trace. The existing prototype `src/raman/imaging/preprocess.py:259-306` (`make_figures` → `01_pixel_stages.png`) does almost exactly this and is the script to copy; its rendered output is already on disk at `reports/figures/huh7_singlecell_5_26_26/preprocess/01_pixel_stages.png` and is a good sanity check for curve shape (the 0.95-quantile pixel shows the CH-stretch envelope near 2900 cm⁻¹ and a strong ~1090 cm⁻¹ feature).
2. **Real y-tick values** for each of the six rows, read off those exported arrays. Do not invent them; if the export is not run before the deck, print each row's y range as `[PLACEHOLDER — presenter to supply]`.
3. **Panel B inset.** From a saved session: one cell's `art["spectra"][i]` and the 5 curves in `art["point_spectra"][cell_id]`, plus `art["wn"]`, produced by `raman.analysis.analysis_ingest.build_art_from_merged`. Which session and which cell id: `[PLACEHOLDER — presenter to supply]`. The `max |Δ|` between the per-cell curve and the mean of the per-point curves must be computed from those arrays, not estimated.
4. **Locator stage numbers** for the RE-JOIN run, reconciled against F19: `[PLACEHOLDER — presenter to supply]`.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in scientific slide, white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left: "What we do to a spectrum — and the two per-cell layers it produces"; "PIPELINE" and "F25" top-right in grey `#5B6572`. Split the body 7:5. Left panel: six stacked line plots sharing one x-axis "Raman shift (cm⁻¹)" from −330 to 3820, ticks 0/1000/2000/3000; every trace green `#17A81A`, 1.5 px. Fill the regions outside 370–3100 with `#DDE1E7` plus 45° `#98A1AC` hatch, labelled "dropped by crop", with dashed `#C7CDD6` verticals at 370 and 3100. Right-align small grey caps chips per row: "RAW · 1024 ch · CCD counts", "① CROP · 370–3100 cm⁻¹ · 1024 → 668 ch", "② DESPIKE · Whitaker–Hayes, |z| > 7, ±4 pts", "③ arPLS BASELINE · λ = 1e6 · subtracted", "④ SAVITZKY–GOLAY · window 9, order 3", "⑤ L2 NORMALISE · unitless". In row ③ overplot a dashed `#5B6572` baseline labelled "estimated baseline (arPLS)". Between rows ② and ③ place a crimson `#C0392B` badge "!" reading "Crop runs BEFORE despike". Right panel top: a branch — five green sparklines → chip "− measured blank" → splits to "fit_transform() → art["spectra"] · PER-CELL LAYER" and "transform() each → art["point_spectra"] · PER-POINT LAYER", joined by a teal `#0F766E` chip "✓ ONE FITTED PREPROCESSOR". Right panel bottom: one plot, x 370–3100 cm⁻¹, y "Intensity (L2-normalised, unitless)", green solid curve "per-cell layer" over a grey dashed curve "mean of the per-point curves — not stored". Bottom strip, 3 px green rule: "Five deterministic stages make a unit-norm residual — and because two of them are non-linear, the per-cell curve is not the mean of the per-point curves."

---

### F26 — Where the handoffs break: the pipeline's fracture points

**Section:** Pipeline · **Priority:** core · **Type:** pipeline spine with fracture symbols at each seam; each fracture annotated with failure mode, guard, and built/planned status

**Why this figure exists**

Every other Pipeline figure in this deck shows the happy path, and a reviewer's first honest question is "what happens when it doesn't work?" The answer this platform has to give is uncomfortable: at every seam where an artifact is handed from one owner to the next — segmentation to a later visit, registration to the instrument, the instrument's export back to the app, one batch to another — the characteristic failure produces *no error*. A mis-parsed column name reports exactly what an unmeasured well reports. A re-mounted coverslip can restore a calibration whose every indicator reads green. Without this figure the audience assumes silence means success, and the guards that actually earn trust in the numbers — a hard refusal, a held-out accuracy gate, a re-hashed mask — look like defensive engineering trivia rather than the reason the results are believable. It also states plainly which seam is still unguarded, which is the honest state of the program.

**The one takeaway**

*At every seam the failure is silent, not loud: two seams now refuse outright, one only warns, and the last has no guard built yet.*

**What it must show**

Five pipeline stations, four broken seams, four fracture cards. All quantities below are verified in the repo unless flagged.

- **Station 1 — SEGMENT**, `targeting_segmentation.py`, role "BF .tiff → cell ids".
- **Station 2 — REGISTER**, `landmark_fit.py`, role "landmarks → pixel→stage (µm)".
- **Station 3 — ACQUIRE**, `targeting_export.py`, role "WITec point list, 532 nm".
- **Station 4 — RE-JOIN**, `pointlist_results.py`, role "names → per-cell spectra".
- **Station 5 — MODEL**, `analysis/ml/ — not present`, role "one governed split → prediction". Verified: `src/raman/analysis/ml/` does not exist on disk. Drawn vertical-hatched (= planned, not built).
- **Fracture 1 (seam SEGMENT | REGISTER, caption "later visit") — re-segmentation renumbers every cell.** Cell ids *are* cellpose label ids, so re-segmenting silently re-attaches each prior round's spectra to a different cell. Guard = **REFUSE**, three layers, all built: `_on_segment_mosaic` returns outright for a well with committed rounds and `_refresh_segment_lock` greys the button (`targeting_segmentation.py`); `read_session` re-hashes the mask and raises `DataModelError` on a `labels_sha256` mismatch (`session_io.py`); `build_art_from_merged` raises when a committed well has `n_unmatched > 0` (`analysis_ingest.py`). Status **BUILT**.
- **Fracture 2 (seam REGISTER | ACQUIRE, caption "export coordinates") — a re-mounted coverslip with a restored transform.** Reopening a committed well used to restore the previous mount's pixel→stage map, fully green and pointing nowhere; and at the 4–6 landmarks of a re-registration least squares absorbs a mis-click, so in-sample RMS also reads fine. Verified numbers (`configs/config.yaml:163–175`): `landmark_max_rms_residual_um = 5.0` µm; recorded measured case **RMS 3.8 µm passes ≤ 5 while the held-out residual is 10.0 µm**; `landmark_scale_tol = 0.02` (2 %); `landmark_max_loo_residual_um` is left unset and therefore defaults to the same 5.0 µm (`targeting_acquisition.py`). Guard = **REFUSE**, built: `apply_reopen_safe_state` sets `um_per_px` to `None` and strips the landmarks' stage µm + Z; `reopen_export_block_reason` blocks coordinate export until a fresh fit (`targeting_export.py`); the gate is `max(loo_residuals_um)` — leave-one-out / PRESS — not in-sample RMS (`landmark_fit.py`). Status **BUILT**.
- **Fracture 3 (seam ACQUIRE | RE-JOIN, caption "read results back") — an unparseable point name is invisible.** The point *name* is the only join key back to a cell. `parse_point_name` accepts `{group}c{cid}_p{k}`, `blank_{nnn}` and legacy `cell_{nnnn}`; every caller (`scan_measured_cell_ids`, `point_list_cell_ids`, `remaining_point_list_rows`) catches the `ValueError` and skips the column. An export in which none parse yields an empty measured set, and the app then reports the literal string **"ERROR: no cell columns found — is this a WITec spectra export?"** — the same thing an unmeasured well reports. Guard = partial: refuses on an empty set, and warns when the overlap ratio is below **0.2** (`hit / max(len(measured), 1) < 0.2`, `targeting_acquisition.py`); each skipped column logs at DEBUG only, and the default level is INFO (`app_logging.py`, override `RAMAN_LOG_LEVEL=DEBUG`). Open gap: the *count* of dropped columns is never surfaced. Status **PARTLY BUILT**.
- **Fracture 4 (seam RE-JOIN | MODEL, caption "pool batches") — same length, different wavenumbers.** `merge_band_results` asserts a shared wavenumber axis **only within one merge** and never resamples (raises `"wavenumber axis mismatch in …: bands must share one axis"`). Across batches, grating repositioning plus a per-session `crop_range` give different native axes; the planned cross-batch assembly stacks them with no axis check, so columns misalign — same column count, different cm⁻¹ per column — giving wrong predictions with no crash. Guard = **RESAMPLE OR REFUSE**, specified only (challenge A14, `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md`): resample every batch onto one project canonical grid, record per-batch axis provenance and the max resampling residual in the manifest, refuse to pool beyond a drift tolerance. Drift tolerance value = **[PLACEHOLDER — presenter to supply]**. Status **SPECIFIED, NOT BUILT**.
- **Return-visit arc** from RE-JOIN back to SEGMENT, labelled with the artifact that makes multi-visit work: the same `bf.tiff`, bit-identical, so cell identity never moves.
- **Reading order of the status stripes must degrade left→right**: BUILT · BUILT · PARTLY BUILT · SPECIFIED, NOT BUILT. That gradient is the figure's 3-metre silhouette.

**Layout**

Single panel, 13.333 × 7.5 in, margins per the system (L/R 0.55 in, top 0.45 in, bottom 0.40 in); live width 12.23 in.

- **Title band, y 0.45–1.20 in.** `Where the handoffs break: the pipeline's fracture points` at TITLE (28 pt / 600), left margin, one line. `F26` in ANNOTATION mono `INK-2` at the top-right, with `PIPELINE` in ANNOTATION caps `INK-2` on the title baseline at the right margin.
- **Return arc, y 1.25–1.55 in.** A shallow 2 px `INK-2` dataflow arc with an open 30° V-head, running right→left from above station 4 to above station 1. Label rides the arc, centred, ANNOTATION.
- **Spine rail, y 1.55–2.25 in (0.70 in tall).** Five station boxes, each 2.05 in wide with 0.50 in gaps: box left edges at x = 0.55, 3.10, 5.65, 8.20, 10.75 in. Each box is `PANEL` fill + 1 px `RULE` border, no accent bar, no shadow. Inside: station name in LABEL caps (16 pt / 500, +40/1000 letterspacing, `INK`) on the first line; the one-line role in ANNOTATION `INK-2`; the module basename in ANNOTATION mono `INK-2` on the last line. Station 5 is filled with a vertical-hatched `NEUTRAL-1` instead of flat `PANEL`.
- **Four struck seams**, centred in each gap at x = 2.85, 5.40, 7.95, 10.50 in, vertical centre y = 1.90 in. Each is the forbidden-path motif: a 2 px `PROBLEM` dashed (`4,3`) left→right arrow, 0.50 in long, with a `PROBLEM` `✕` at its midpoint. A 2-word ANNOTATION `INK-2` caption sits 0.16 in above each seam.
- **Drop lines.** From each `✕`, a 1 px `RULE` hairline drops 0.25 in, then doglegs (max 45°) to the top-centre of its card. Cards are wider than the gaps, so lines 1 and 4 lean outward and 2 and 3 lean inward; this is intended and reads as ownership.
- **Four fracture cards, y 2.75–5.90 in (3.15 in tall).** Width (12.23 − 3 × 0.30) / 4 = **2.83 in** each; left edges at x = 0.55, 3.68, 6.81, 9.94 in. Card = `PANEL` fill, 1 px `RULE` border, 0.18 in inner padding. Internal stack, top to bottom: (a) 0.55 in header row — 0.26 in badge at the left, fracture name in LABEL / 500 `PROBLEM` wrapping to two lines; (b) 1 px `RULE` divider; (c) ~1.15 in — `WHAT IT LOOKS LIKE` in ANNOTATION caps `INK-2`, then the failure sentence in ANNOTATION `INK`; (d) 1 px `RULE` divider; (e) ~1.05 in — a 0.26 in guard chip plus the guard verb in ANNOTATION caps, then the guard sentence in ANNOTATION `INK` (card 3 adds one closing line in `PROBLEM`); (f) the status word in ANNOTATION caps at the card's bottom-right, 0.10 in above (g) a 4 px BUILD-STATUS stripe running the full card width along the bottom edge.
- **Locator inset, 2.60 × 0.52 in, bottom-right**, right edge on the right margin, bottom edge at y 6.55 in. Eighteen segments, six phase groups; fill the segments corresponding to REGISTER through MODEL in `SOFTWARE`, outline the active run 1 px `INK`, leave BENCH inactive `NEUTRAL-1`. Caption `S03–S18 · REGISTER–MODEL` in ANNOTATION — confirm these stage indices against F19 before export; F19 wins if they differ.
- **Takeaway strip, y 6.65–7.10 in**, full width: 3 px `PROBLEM` left rule, then the takeaway sentence in HEAD (20 pt / 600) `INK`.

Reading order: title → rail left-to-right → the four `✕` marks → the four cards left-to-right → takeaway.

**Color & style application**

- `PAPER` `#FFFFFF` canvas; `PANEL` `#F5F7FA` for every station box and every card; `RULE` `#C7CDD6` for all borders, dividers and drop-line hairlines.
- `INK` `#1F2937` for the title, station names, card body text and the takeaway. `INK-2` `#5B6572` for roles, module basenames, seam captions, the arc label, the section tag and the locator caption.
- `PROBLEM` `#C0392B` — and only this — for the four struck seam arrows, the four `✕` marks, the four problem badges, the four fracture names, card 3's OPEN line, card 4's open-guard outline and verb, and the takeaway's 3 px left rule. This is the figure's dominant semantic colour.
- `FIX` `#0F766E` for the three built guard chips (filled rounded square, white `✓`) on cards 1, 2, 3. Card 4's guard chip is the OPEN variant: `PANEL` fill, 1.5 px `PROBLEM` outline, `PROBLEM` `!`.
- `SOFTWARE` `#46618C` for the solid BUILT status stripes (cards 1 and 2) and the active locator segments. `NEUTRAL-2` `#BFC6CF` at 50 % for the PARTLY BUILT stripe (card 3). `NEUTRAL-3` `#98A1AC` vertical hatch for the SPECIFIED, NOT BUILT stripe (card 4) and for station 5's fill (`NEUTRAL-1` `#DDE1E7` ground, `NEUTRAL-3` vertical hatch). `NEUTRAL-1` `#DDE1E7` for inactive locator segments.
- Motifs reused verbatim: §6.7 struck-out/forbidden path (dashed `PROBLEM` arrow + midpoint `✕`) as the fracture symbol; §6.7 dataflow arrow (2 px `INK-2`, open 30° V-head) for the return-visit arc; §6.8 problem badge; §6.9 fix badge and its OPEN variant; §6.11 BUILD-STATUS stripe. Hatch angle is vertical throughout (= planned/not built) — no 45° hatch appears in this figure.
- No reserved physical or statistical hue appears: no `RAMAN-532`, `FL1`, `FL2`, `CELL-EDGE`, `NUCLEUS`, `SIG`. Redundant encoding is satisfied by fill state (solid / 50 % / vertical hatch), badge glyph (`✓` vs `!`) and the printed status word, so the four statuses survive greyscale.
- Dark variant: swap `PAPER`→`#12161B`, `PANEL`→`#1B2129`, `RULE`→`#39414B`, `INK`→`#EDEFF2`, `INK-2`→`#A6AEB8`, `PROBLEM`→`#E8695B`, `FIX`→`#31A79D`, `SOFTWARE`→`#7C9BC9`, neutrals to their dark column. Geometry, hatch and dashes unchanged.

**Annotations & callouts**

Title: `Where the handoffs break: the pipeline's fracture points`
Section tag: `PIPELINE` · ID: `F26`

Stations (name / role / module):
`SEGMENT` / `BF .tiff → cell ids` / `targeting_segmentation.py`
`REGISTER` / `landmarks → pixel→stage (µm)` / `landmark_fit.py`
`ACQUIRE` / `WITec point list, 532 nm` / `targeting_export.py`
`RE-JOIN` / `names → per-cell spectra` / `pointlist_results.py`
`MODEL` / `one governed split → prediction` / `analysis/ml/ — not present`

Seam captions (left→right): `later visit` · `export coordinates` · `read results back` · `pool batches`

Return arc: `Return visit — the same bf.tiff, bit-identical: cell identity never moves.`

Card 1 — name `Re-segmentation renumbers every cell`
`WHAT IT LOOKS LIKE` — "Cell ids are cellpose label ids. Segment again on a return visit and each prior round's spectra silently re-attach to a different cell."
`✓ GUARD — REFUSE` — "Locked, not confirmed: the handler refuses and greys the button; session_io re-hashes the mask (labels_sha256) and raises; analysis_ingest raises on an unmatched measured cell."
Status: `BUILT`

Card 2 — name `A re-mounted coverslip, a restored transform`
`WHAT IT LOOKS LIKE` — "Reopening restored the previous mount's pixel→stage map: fully green, pointing nowhere. In-sample RMS hides it — 3.8 µm passes ≤ 5.0 µm while the held-out residual is 10.0 µm."
`✓ GUARD — REFUSE` — "Reopen nulls um_per_px and strips the landmarks' stage µm + Z; export stays blocked until a fresh fit. Gate = worst leave-one-out (PRESS) residual ≤ 5.0 µm; scale inherited, 2 % tolerance."
Status: `BUILT`

Card 3 — name `An unparseable point name is invisible`
`WHAT IT LOOKS LIKE` — "The point name is the only join key. A column that is not c{id}_p{k}, blank_{nnn} or cell_{nnnn} is skipped — and a whole export of them reports 'no cell columns found'."
`✓ GUARD — COUNT` — "Refuses an empty measured set; warns when < 20 % of the scan's ids exist in this segmentation. Each skipped column logs at DEBUG only (default INFO)."
`OPEN — the number of columns dropped is never counted.`
Status: `PARTLY BUILT`

Card 4 — name `Same length, different wavenumbers`
`WHAT IT LOOKS LIKE` — "merge_band_results asserts a shared axis only WITHIN one merge and never resamples. Pool two batches — grating moved, crop differs — and columns misalign: wrong predictions, no crash."
`! GUARD — RESAMPLE OR REFUSE` — "The governed split choke-point must resample every batch onto one project canonical grid, record per-batch axis provenance, and refuse past a drift tolerance of [PLACEHOLDER — presenter to supply]."
Status: `SPECIFIED, NOT BUILT`

Locator caption: `S03–S18 · REGISTER–MODEL`

Takeaway: `At every seam the failure is silent, not loud: two seams now refuse outright, one only warns, and the last has no guard built yet.`

Machine strings set in JetBrains Mono at the same pt size as their neighbours: `bf.tiff`, `c{id}_p{k}`, `blank_{nnn}`, `cell_{nnnn}`, `um_per_px`, `labels_sha256`, `merge_band_results`, `session_io`, `analysis_ingest`, and every module basename.

**Deliberately omitted**

- The other seams that already hold (blanks per round, FL-gate round matching, band-index reset) — one figure, one claim.
- Exact line numbers and full repo paths — module basenames carry it; paths are decoration here.
- The mechanics of `parse_point_name`'s regex — the failure, not the parser, is the point.
- The cross-round `sample_points` / per-point provenance thread — it belongs to the ML dataflow figure, not this one.
- A legend — every colour is directly labelled by its badge, verb or status word.

**Data / assets needed**

None — fully schematic, and every quoted number is already verified in the repo (`configs/config.yaml:163–175` for 5.0 µm / 3.8 µm / 10.0 µm / 2 %; `targeting_acquisition.py` for the 0.2 overlap warning and the "no cell columns found" string; `pointlist_results.py` for the axis assertion; `session_io.py` and `analysis_ingest.py` for the frozen-labels refusals; the absence of `src/raman/analysis/ml/`). The presenter must supply exactly two things: (1) the **cross-batch axis drift tolerance** for card 4, currently `[PLACEHOLDER — presenter to supply]`; (2) confirmation of the **S-stage indices** in the locator caption against the F19 master workflow.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide on white `#FFFFFF`, Inter type, no shadows or 3D. Top-left title in 28 pt semibold `#1F2937`: "Where the handoffs break: the pipeline's fracture points"; `F26` and `PIPELINE` top-right in 13 pt `#5B6572`. Across the middle-upper area place five equal boxes (fill `#F5F7FA`, 1 px `#C7CDD6` border) labelled SEGMENT, REGISTER, ACQUIRE, RE-JOIN, MODEL, each with a small grey role line and a monospace module name; give MODEL a vertical-hatched `#DDE1E7` fill. Between consecutive boxes draw a short 2 px dashed `#C0392B` arrow with a red `✕` at its midpoint — four breaks, captioned above in 13 pt grey: "later visit", "export coordinates", "read results back", "pool batches". From each `✕` drop a thin `#C7CDD6` hairline to one of four equal cards below (fill `#F5F7FA`, 1 px `#C7CDD6`). Each card carries a red `#C0392B` badge with `!` and a red fracture title, a 13 pt failure paragraph, a teal `#0F766E` chip with a white `✓` plus the guard sentence, and along its bottom edge a 4 px status stripe: solid `#46618C` on cards 1–2 (BUILT), 50 % `#BFC6CF` on card 3 (PARTLY BUILT), vertical-hatched `#98A1AC` on card 4 (SPECIFIED, NOT BUILT); card 4's chip is instead outlined `#C0392B` on `#F5F7FA`. Add a thin grey return arc above the boxes from RE-JOIN back to SEGMENT. Bottom: a 3 px `#C0392B` rule and one 20 pt semibold sentence.

---

> **REVISION: MERGE→G02** — F08 is a scope statement about one stain; G02 is the auditable version of the same statement. F27's four reject gates become G02's 'what fills an empty column', which fixes G02's missing so-what and stops F27 reading as a claimed capability.

### F27 — Adding stain N+1: the platform is a protocol with four reject gates

**Section:** Pipeline · **Priority:** supporting · **Type:** numbered vertical pipeline with four reject gates as branching diamonds, each reject arm labelled with what it forces instead; boxes shaded by build status

**Why this figure exists**

The audience's silent question after the live/dead results is "so you trained one classifier — why is this a platform?" This figure answers it by showing that adding stain N+1 is a fixed, written-down admission procedure, not a fresh modelling project. Its credibility rests on the four points where the procedure is allowed to return *no*: refuse a plate design that has no paired unstained control, refuse wavenumbers that carry the stain's own spectral footprint, refuse to pool batches whose wavenumber axes have drifted, and refuse to call a single-batch number a generalization result. Without it the talk sounds like a result; with it the talk sounds like a method. It also carries the honest admission that today `n_batches == 1`, so the fourth gate currently fires on this project's own worked example — the spec states plainly that with one batch LOBO is impossible and any result must be labelled within-batch / optimistic (`docs/superpowers/specs/2026-07-15-ml-tab-design.md` §7).

**The one takeaway**

*Adding a stain is a fixed recipe with four points where the platform is allowed to refuse — and today the batch gate refuses this project's own worked example.*

**What it must show**

- **Seven numbered steps, top to bottom** (source: `docs/superpowers/specs/2026-07-15-ml-tab-design.md` §§3, 7, 10.1, 11, 12.1, 13 and `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md` gap 21, A14):
  1. `Design the plate — stained + paired unstained arms`
  2. `Acquire label-free Raman on both arms`
  3. `Screen for a stain artifact, whole spectrum`
  4. `Assemble through the governed split choke-point`
  5. `Train with the two mandatory controls`
  6. `Validate leave-one-batch-out`
  7. `Register a self-contained model package`
- **Build status per step, as a stripe + a word** — this is the anti-overclaim device and must not be dropped:
  - Step 1 = **PARTLY BUILT**. The Experiment/plate container ships (`src/raman/app/experiment_panel.py`), but the unstained-control design check does not: `grep -rn "unstained" src/` returns **zero hits** (verified this session); it is specified only, in program-plan gap 21 ("the Experiment tab **warns** when a plate has no unstained-control well-group … surfaced **before acquisition** (can't be retrofitted)").
  - Step 2 = **BUILT**. The targeting round-trip (segment → gate → export WITec point list → merge) ships; config defaults `points_per_cell: 5` and `blank_count: 10` (`configs/config.yaml:179–180`, verified).
  - Steps 3–7 = **SPECIFIED, NOT BUILT**. `src/raman/analysis/ml/` does not exist (verified: no such directory); the only supervised estimator in `src/` is a `GaussianProcessRegressor` used for spatial kriging in `src/raman/analysis/field_reconstruction.py:270, :296` — a chemistry-field reconstructor, not a stain predictor (`docs/superpowers/specs/2026-07-19-ml-plan-revision-and-chemical-priors.md` D1, verified).
- **Gate 1 — design.** Question: `Plate carries a paired same-batch unstained control?` Reject arm: `REJECT → Redesign the plate; cannot be retrofitted`. Source: program plan gap 21.
- **Gate 2 — wavelengths.** Question: `Every wavenumber certified clean at Δ?` Two-test screen, run per stain over the whole spectrum, never assumed: detection = two-tailed permutation test, **N = 10,000**, stained vs unstained, scored with the more sensitive **permutation-FDR** (`group_stats.fdr_sig`) rather than the conservative max-stat FWER; certification = per-wavenumber **equivalence test (TOST / bootstrap Δ-CI**, `group_stats.ci_lo` / `ci_hi`) against a pre-registered margin **Δ = 0.2 × per-wavenumber biological SD**, fixed before running and never tuned to results. Reject arm: `REJECT → Crop those bands, or acquire more cells`. Sources: ml-tab-design §10.1(1) (verified); the primitives already ship — `n_perm: int = 10000` default and the `fdr_sig` / `ci_lo` / `ci_hi` fields are live at `src/raman/analysis/group_stats.py:146, :40, :48, :60` (verified). The tested window is the `[370.0, 3100.0]` cm⁻¹ crop (`configs/config.yaml:60`, verified). Numeric value of Δ in L2-normalised units: **[PLACEHOLDER — presenter to supply]**.
- **The verdict map is four-state, and "underpowered" never becomes "clean"**: `certified-clean · artifact-confirmed · negligible-difference · underpowered → inconclusive, needs more cells`. Expected outcome for the one stain in hand (Thermo Fixable Blue, UV-excited ~350 nm ex / ~450 nm em, spectrally separate from 532 nm) is *certified clean, empty mask* — but the spec requires it demonstrated, not assumed (ml-tab-design §10.1(1), verified).
- **Gate 3 — pooling.** Question: `All batches on one canonical wavenumber grid?` The choke-point resamples every batch onto a project canonical grid and **refuses to pool** batches whose native axes exceed a drift tolerance; without it two batches stack silently (same length, different wavenumbers → wrong predictions, no crash). Reject arm: `REJECT → Do not pool these batches`. Sources: ml-tab-design §13 and program plan A14 (verified).
- **Gate 4 — generalization.** Question: `n_batches ≥ 2 for a held-out-batch result?` `batch_id` = one prep / day / operator run, explicitly not the well and not the plate; the choke-point picks the coarsest available grouping and refuses to emit a generalization metric at `n_batches == 1`. Reject arm: `REJECT → Label it within-batch, not generalization`. Sources: ml-tab-design §7 (verified).
- **One problem badge on gate 4:** `FIRES TODAY · n_batches = 1` (ml-tab-design §7: "with one batch today, LOBO is impossible", verified).
- **Step 5's two controls named in place:** morphology-only (cell area) baseline and a label-permutation negative control, so "beats chance" and "beats trivial" are always visible; both already exist as approaches `null` and `morphology-only` in `experiments/livedead_ml_experiment.py` (module docstring, verified).
- **Step 7's package contents, one ANNOTATION line:** `manifest.json · preprocessor.json + fitted arrays · skops / native JSON / safetensors · model_card.md` — never bare weights, because a model without its fitted preprocessor silently produces garbage rather than erroring (ml-tab-design §12.1, verified). Ship condition, one line: trust badge `validated cross-batch / within-batch-only / experimental` (§11, verified).

**Layout**

Single panel, no sub-panels. Canvas 13.333 × 7.5 in. TITLE band 0.45–1.20 in; body 1.30–6.45 in; TAKEAWAY strip from 6.65 in.

Two vertical columns, one reading order (strictly top to bottom):

- **Spine column, x = 0.55 → 6.05 in (45 % of live width).** Eleven stacked rows alternating step boxes and gate diamonds, connected by 2 px solid `INK` causality arrows (solid filled triangular heads) with ~0.09 in stubs between rows. Row schedule, top to bottom: box 1 (y 1.30–1.66) · **gate 1** (0.44 in diamond, y 1.75–2.19) · box 2 (2.28–2.64) · box 3 (2.73–3.09) · **gate 2** (3.18–3.62) · box 4 (3.71–4.07) · **gate 3** (4.16–4.60) · box 5 (4.69–5.05) · box 6 (5.14–5.50) · **gate 4** (5.59–6.03) · box 7 (6.09–6.45). Boxes 0.36 in tall, full 5.50 in wide, holding one line: the step number in `INK-2`, a middot, then the step name at LABEL size. Diamonds are centred on the spine axis at x = 3.30 in, 0.44 in across (a uniform scale-down of the 0.55 in motif). `PASS` in ANNOTATION sits immediately left of each diamond at x ≈ 2.60 in; the pass arm is the spine continuing downward.
- **Right column, x = 6.20 → 12.78 in (55 %).** Nothing is drawn here except text and reject arrows, and each item sits on the same baseline as its spine row.
  - On **box rows**: the build-status word in ANNOTATION caps (`BUILT` / `PARTLY BUILT` / `SPECIFIED, NOT BUILT`), a middot, then a ≤ 55-character ANNOTATION detail. On the last row (box 7) this text must terminate before x = 10.10 in so it clears the locator inset.
  - On **gate rows**: the gate question in ANNOTATION `INK`, anchored at the diamond's right vertex and running from x = 3.62 to ≈ 7.20 in; then a 2 px `PROBLEM` dashed (4,3) arrow from x 7.30 → 7.90 in; then the reject consequence from x 8.00 in — `REJECT →` in ANNOTATION caps `PROBLEM` followed by a ≤ 42-character LABEL-weight consequence in `PROBLEM`.
- **Problem badge** (motif 8): a 0.26 in filled `PROBLEM` rounded square with a white `!`, placed at x = 0.55 in, vertically centred on gate 4's row, with its one-line text in `PROBLEM` running to the right up to the spine.
- **Locator inset**: bottom-right, 2.60 × 0.52 in, right edge at 12.78 in, bottom edge at 6.45 in. All 18 segments filled `SOFTWARE` with a single 1 px `INK` outline around the whole run — this figure is the whole rail. Caption: `S01–S18 · BENCH → MODEL`.

Object budget: the spine reads as one object, plus four gate accents, plus one badge and the locator — six primary objects. No plot axes, no data marks, no legend.

**Color & style application**

- `PANEL` `#F5F7FA` fill + 1 px `RULE` `#C7CDD6` border on every step box; no shadow, no rounded card, no gradient.
- **BUILD-STATUS stripe** (motif 11), 4 px along each box's bottom edge, full box width: solid `SOFTWARE` `#46618C` = BUILT (box 2 only) · `NEUTRAL-2` `#BFC6CF` at 50 % = PARTLY BUILT (box 1 only) · vertical-hatched `NEUTRAL-3` `#98A1AC` = SPECIFIED, NOT BUILT (boxes 3–7). Vertical hatch is the system's fixed "planned / not-built" angle; the status word repeats the encoding in text, so colour never carries it alone.
- `GATE` diamonds: `INK` `#1F2937` 1.5 px outline, `PANEL` `#F5F7FA` fill — neutral until a branch is taken.
- Pass arms: causality arrow, 2 px solid `INK` `#1F2937`, solid filled triangular head. Reject arms: 2 px `PROBLEM` `#C0392B` dashed `4,3`, open 30° V-head, per motif 10.
- All reject consequence text `PROBLEM` `#C0392B`; the single problem badge `PROBLEM` fill with a white `!` (motif 8).
- Body type `INK`; questions, details, units, status words `INK-2` `#5B6572`; the `[PLACEHOLDER — presenter to supply]` string, if drawn, in ANNOTATION `INK-2`.
- TAKEAWAY strip left rule 3 px in `PROBLEM` `#C0392B` — the gates are the figure's dominant semantic.
- Reserved hues deliberately absent: no `RAMAN-532` green, no `FL1` blue, no `FL2`, no `SIG` purple, no `FIX` teal. Nothing here is a spectrum, a channel, a verdict mark, or a shipped fix.
- Motifs reused: architecture layer-block with build-status stripe (§6.11), gate/reject diamond (§6.10), causality vs struck-out arrow (§6.7), problem badge (§6.8), locator inset (§5).
- Dark variant: swap `PAPER`/`PANEL`/`RULE`/`INK`/`INK-2`/`NEUTRAL-*` to the dark column, `PROBLEM` → `#E8695B`, `SOFTWARE` → `#7C9BC9`; hatch angles, dash patterns and layout unchanged.

**Annotations & callouts**

- Title: `Adding stain N+1: the platform is a protocol with four reject gates`
- Section tag (top right, ANNOTATION caps, `INK-2`): `PIPELINE` · Figure ID above it, ANNOTATION mono: `F27`
- Step boxes (LABEL, with number and middot):
  - `1 · Design the plate — stained + paired unstained arms`
  - `2 · Acquire label-free Raman on both arms`
  - `3 · Screen for a stain artifact, whole spectrum`
  - `4 · Assemble through the governed split choke-point`
  - `5 · Train with the two mandatory controls`
  - `6 · Validate leave-one-batch-out`
  - `7 · Register a self-contained model package`
- Right-column box-row text (ANNOTATION):
  - `PARTLY BUILT · plate container ships; the design check does not`
  - `BUILT · segment → gate → WITec point list → merge · 5 points/cell + 10 blanks`
  - `SPECIFIED, NOT BUILT · permutation N = 10,000 + TOST at Δ = 0.2 × biological SD`
  - `SPECIFIED, NOT BUILT · stamps splits, honours exclusions, FL-leak guard`
  - `SPECIFIED, NOT BUILT · morphology-only baseline + label-permutation control`
  - `SPECIFIED, NOT BUILT · batch_id = one prep / day / operator run`
  - `SPECIFIED, NOT BUILT · manifest + fitted preprocessor + model card`
- Gate questions (ANNOTATION, `INK`):
  - `Plate carries a paired same-batch unstained control?`
  - `Every wavenumber certified clean at Δ = 0.2 × biological SD?`
  - `All batches on one canonical wavenumber grid?`
  - `n_batches ≥ 2 for a held-out-batch result?`
- Reject arms (`REJECT →` ANNOTATION caps `PROBLEM`, then LABEL `PROBLEM`):
  - `REJECT → Redesign the plate; cannot be retrofitted`
  - `REJECT → Crop those bands, or acquire more cells`
  - `REJECT → Do not pool these batches`
  - `REJECT → Label it within-batch, not generalization`
- Problem badge line (LABEL, `PROBLEM`): `FIRES TODAY · n_batches = 1`
- One ANNOTATION line under gate 2, `INK-2`: `Verdict map: certified-clean · artifact-confirmed · negligible-difference · underpowered (never silently clean)`
- Locator caption (ANNOTATION): `S01–S18 · BENCH → MODEL`
- Takeaway strip (HEAD, 600): `Adding a stain is a fixed recipe with four points where the platform can refuse — and today the batch gate refuses our own worked example.`

**Deliberately omitted**

- The source material's fifth checkpoint (the two mandatory controls, "Gate C") is drawn as step 5's text rather than a fifth diamond — the assigned takeaway names exactly four refusals, and a fifth diamond breaks the object budget.
- The masked-input preprocessing recipe, confound residualization and the gradient-reversal arm (ml-tab-design §10.1(3)–(5)) — that is the *consequence* of gate 2 firing, a separate figure.
- The model zoo, HPO, token fusion and the data-sufficiency engine — none of them are places the platform says no.
- Conformal intervals, calibration curves and the OOD abstain check (§11) — post-ship qualifiers, one line of ship condition is enough here.
- Any per-stain numbers, AUC/ρ values or cell counts — this figure is the protocol, not a result.

**Data / assets needed**

None — fully schematic; every string on the figure is quoted from a spec or a config already in the repo. The presenter supplies only one thing: the numeric value of the pre-registered equivalence margin Δ in L2-normalised units, drawn as `[PLACEHOLDER — presenter to supply]` until fixed. Verification anchors, should the presenter need them: `docs/superpowers/specs/2026-07-15-ml-tab-design.md` (§§3, 7, 10.1, 11, 12.1, 13), `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md` (gap 21 at line 376, A14 at line 406), `docs/superpowers/specs/2026-07-19-ml-plan-revision-and-chemical-priors.md` (D1 at line 40), `configs/config.yaml:60, 179–180`, `src/raman/analysis/group_stats.py:40, 48, 60, 146`, `src/raman/analysis/field_reconstruction.py:270, 296`, `experiments/livedead_ml_experiment.py` (module docstring).

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide, white `#FFFFFF`, Inter type, no shadows or gradients. Title top-left at 28 pt `#1F2937`: "Adding stain N+1: the platform is a protocol with four reject gates"; top-right 13 pt `#5B6572`: "F27" above "PIPELINE". Body: a vertical flowchart down the left 45 %. Seven pale boxes (fill `#F5F7FA`, 1 px border `#C7CDD6`, 0.36 in tall, 5.50 in wide) labelled at 16 pt "1 · Design the plate — stained + paired unstained arms", "2 · Acquire label-free Raman on both arms", "3 · Screen for a stain artifact, whole spectrum", "4 · Assemble through the governed split choke-point", "5 · Train with the two mandatory controls", "6 · Validate leave-one-batch-out", "7 · Register a self-contained model package". Each box has a 4 px bottom stripe: box 2 solid `#46618C`, box 1 solid `#BFC6CF`, boxes 3–7 vertically hatched `#98A1AC`. Between boxes 1–2, 3–4, 4–5 and 6–7 place a 0.44 in diamond, outline `#1F2937`, fill `#F5F7FA`, joined by 2 px solid `#1F2937` arrows with filled heads. From each diamond a 2 px dashed `#C0392B` arrow runs right to red text "REJECT → Redesign the plate; cannot be retrofitted", "REJECT → Crop those bands, or acquire more cells", "REJECT → Do not pool these batches", "REJECT → Label it within-batch, not generalization". Beside the fourth diamond a filled `#C0392B` square with a white "!" and "FIRES TODAY · n_batches = 1". Bottom strip: 3 px `#C0392B` rule then 20 pt takeaway.

---
