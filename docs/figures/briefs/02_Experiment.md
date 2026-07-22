# Experiment — 13 figures

| ID | Status | Priority | Title |
|---|---|---|---|
| F09 | KEEP | core | What one sample physically is: plate → well → glued coverslip → cell → 1.3 µm laser spot |
| F10 | KEEP | core | The pHDF/H₂O₂ senescence plate: dose by row, harvest day by half, stain by column |
| F11 | MERGE→F05 | core | Why we stopped area-scanning: one 11-hour map versus targeted multi-point acquisition |
| F12 | MERGE→G09 | core | Experiment 1 — The live/dead virtual-staining baseline everything else is measured against |
| F13 | KEEP | core | Experiment 2 — The bottleneck was the label: per-point footprint FL beats the whole-cell mean |
| F14 | MERGE→F99 | supporting | Experiment 3 — Validating the fluorescence flat-field correction, and finding a sample tilt |
| F15 | KEEP | core | Experiment 4 — How many Raman points per cell are enough? One dense grid, every budget |
| F16 | KEEP | supporting | Experiment 5 — Cross-session re-acquisition: a within-sample storage QC, deliberately not a biology claim |
| F17 | MERGE→F67 | supporting | Experiment 6 — The stain-artifact screen: proving the model did not just learn the dye |
| F18 | MERGE→F101 | deep | Experiment 7 — The band-score axes that failed their own pre-registered positive control |
| G01 | KEEP | core | What the dataset actually is: one prep, one coverslip, one stain — and every cell that fell out on the way |
| G09 | KEEP | core | The live/dead result as an actual plot: predictions, controls, and the estimate that does not exist |
| G10 | KEEP | core | One field of the coverslip: the cells, the stain, and the points the laser visits |

---

### F09 — What one sample physically is: plate → well → glued coverslip → cell → 1.3 µm laser spot

**Section:** Experiment · **Priority:** core · **Type:** schematic length-scale ladder with each tier annotated with its real number

**Why this figure exists**

Three different objects in this project are all casually called "the sample": the well on a 24-well plate, the brightfield mosaic the software registers against, and the diffraction-limited spot the spectrometer actually integrates. Audiences (and lab-mates) collapse them, and then every later claim — points-per-cell, spot independence, single-cell purity, re-acquisition — lands on a mental picture that is wrong by three to four orders of magnitude. One log length axis fixes that permanently: the sample is a 10 × 10 mm glass coverslip glued to a microscope slide, and the measurement is a 1.30 µm circle on it. Without this slide, the talk has to re-explain the geometry every time a new number appears, and the glued-coverslip trick that makes cross-session revisits possible never gets introduced at all.

**The one takeaway**

*The sample is a 10 × 10 mm coverslip glued to a slide and the measurement is a 1.30 µm spot — nearly four decades apart — so one cell gets a handful of points in a fixed brightfield pixel frame, never a map.*

**What it must show**

Verified numbers (all confirmed against the repo by direct read; file:line given):

- **Plate tier** — 24-well plate, wells `A1…D6`; `PLATE_ROWS = "ABCD"`, `PLATE_COLS = range(1, 7)` — `src/raman/session/experiment.py:12-13`. **Plate outer footprint is NOT in the repo → `[PLACEHOLDER — presenter to supply]`.**
- **Well tier** — one well of that plate holds one 10 × 10 mm glass coverslip — `docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md:3`. Seeding: 50,000 pHDF passage-4 cells per well in ~1.5 mL complete DMEM (10 % FBS, 1 % pen-strep) — `protocol:46`. Well growth area is asserted as ~1.9 cm² but is **explicitly unconfirmed** (`docs/superpowers/specs/2026-07-14-experiment-plate-architecture-design.md:159`; registered as Gap 29 / REG #13 in `docs/superpowers/planning-gaps-and-decisions.md:143,166`) — draw it only with the word `UNCONFIRMED`, or omit.
- **Coverslip tier (the sample)** — *"A **well** is one glass coverslip **glued to a microscope slide**"* — `docs/superpowers/specs/2026-07-15-cross-session-reacquisition-design.md:46-47`. **10 mm = 10 000 µm** is the anchor length of the whole figure.
- **Fixed frame** — the same BF file is reused every visit (bit-identical pixel frame); everything in BF-pixel space is invariant across visits, only the pixel→stage transform and focal Z drift — `cross-session-reacquisition-design.md:62-66`; the focus surface is anchored in the BF-pixel frame, not stage coords — `src/raman/targeting/targeting_acquisition.py:303-310`.
- **Cell tier** — debris cutoff `min_cell_area_um2: 40.0` (µm²) at both segmentation and targeting — `configs/config.yaml:128,178`. Measured morphology of the audited 2044-cell session: bounding-box aspect ratio **median 1.50, p90 2.75**, spindly fibroblast-like, **not** round Huh7; median nucleus 365 px² vs median cell 4192 px² = **8.7 % of cell area** — `RESEARCH_NOTEBOOK.md:1320-1326`. **A typical cell length in µm is NOT unambiguously derivable (two sessions in the repo carry different µm/px) → `[PLACEHOLDER — presenter to supply]`.**
- **Sampling** — `points_per_cell: 5` (config default), `blank_count: 10` negative-control blanks per session, `blank_min_distance_um: 30.0` from any cell centroid — `configs/config.yaml:179-184`. Realised density on the real 1.6 GB session: **2044 cells / 5239 measured points = 2.56 points per cell** — `RESEARCH_NOTEBOOK.md:4176, 4227`.
- **Spot tier** — Airy-disk convention `d = 1.22·λ/NA`, implemented in `_laser_spot_diam_um()` — `src/raman/targeting/targeting_registration.py:65-68`. At λ = 532 nm and NA = 0.50 → **Ø 1.30 µm**. The GUI tree golden pins the literal string `532 nm spot Ø 1.30 µm  (1.7 px)` — `RESEARCH_NOTEBOOK.md:6672-6674`.
- **Pixel tier** — 1.30 µm ÷ **0.765 µm/px** = 1.7 BF pixels, where 0.765 µm/px is that session's landmark-fit calibration (2.21 µm over 2.9 px) — `RESEARCH_NOTEBOOK.md:6673`.
- **Independence rule** (one line, at the spot tier) — dense-grid lattice pitch `grid_spacing_um: 3.0` must stay above the spot Ø; the panel warns below ~2× spot because "points below ~2× re-measure the same optical volume" — `configs/config.yaml:197-199`; `src/raman/targeting/targeting_sensor_placement.py:497-500`. Edge margin `grid_edge_margin_um: 1.5` keeps points inside the boundary for single-cell purity — `configs/config.yaml:200`.
- **Derived ratio** (arithmetic on two verified numbers, label it `derived`): 10 mm ÷ 1.30 µm ≈ **7 700×**.

⚠ **Conflict the designer must not silently resolve.** Two objectives appear in the repo. The app-pinned value is 20× Zeiss EC Epiplan-Neofluar, **NA 0.50** → 1.30 µm (`configs/config.yaml:22`; UI default and golden). The 2026-07-14 per-point-FL experiment instead *assumed* 50× Zeiss LD EC Epiplan-Neofluar **NA 0.55** at `pixel_size_um` 0.363 (~3.25 px spot) and flags that the session does not persist NA — `RESEARCH_NOTEBOOK.md:4110-4112`. The wet-lab protocol still says `[FILL IN: objective — config has 20×/0.5]` — `protocol:52`. **Use NA 0.50 / Ø 1.30 µm and carry the footnote.**

**Layout**

Canvas 13.333 × 7.5 in. Title band 0.45–1.20 in: title left at TITLE step; `EXPERIMENT` right-aligned ANNOTATION caps in `INK-2`; `F09` in ANNOTATION mono above it.

BODY 1.30–6.55 in, two stacked rows plus furniture. Reading order is strictly left→right along the top row, then down the leader lines onto the axis.

**Row 1 — four tiles (y 1.35 → 4.05, each 2.90 in wide, 0.30 in gutters, snapped 3 columns each).** Each tile is `PANEL` fill with a 1 px `RULE` border, HEAD-size heading inside the top-left padding.

- **Tile A — "Plate"** (~22 % of body area). Flat orthographic top view of a 24-well plate: 4 rows × 6 columns of plain circles, 1 px `RULE` stroke, `PANEL` fill, row letters A–D at left and column numbers 1–6 above in ANNOTATION. One well (C3) is filled `BF` fill `#E9EBEE` with a 1.5 px `INK` outline. No plate body chamfer, no A1 notch decoration beyond a single 0.10 in corner cut.
- **Tile B — "One well = one sample"** (~26 %). The **coverslip cross-section motif (§6.5)**, orthographic side view only: a wide `BF`-stroked slab = the microscope slide; on top a shorter 0.06 in `BF`-stroked slab = the coverslip; a small `HUMAN` `#A8623C` glue bead at each end of the coverslip; three flattened `CELL-EDGE`-stroked cell glyphs sitting on its upper surface; an `INSTRUMENT` `#3A3F45` truncated trapezoid = the objective above, pointing down. A horizontal dimension line under the coverslip labelled `10 mm`.
- **Tile C — "One cell"** (~26 %). One spindly pHDF cell glyph (aspect ≈ 4, two tapering poles), 2 px `CELL-EDGE` stroke, `BF` fill; one off-centre `NUCLEUS` ellipse at ~9 % of the cell's area (matching the measured 8.7 %); **five filled `RAMAN-532` disks** (acquired state) spread inside it, one at the centroid. `not to scale` in ANNOTATION `INK-2` under the cell.
- **Tile D — "One measurement"** (~26 %). The payoff, drawn **to scale**. A faint 5 × 5 `RULE` grid of BF pixels at 0.765 µm/px; a single filled `RAMAN-532` disk with the 1 px `PAPER` halo ring spanning exactly 1.7 pixels; a dimension line across it labelled `Ø 1.30 µm`; a second, dashed `RAMAN-532` ring at 3.0 µm centre-to-centre showing the lattice pitch. Background of the tile is a fragment of `CELL-EDGE`-stroked cell boundary entering from one corner, so the viewer sees the spot sitting inside a cell.

**Connector band (y 4.05 → 4.55).** Four 1 px `INK-2` leader lines, no arrowheads, taper from each tile's bottom-centre to its tick on the axis below. They cross; that is fine and is itself the message (the plate tick and the spot tick are four decades apart).

**Row 2 — the log length axis (y ≈ 4.75, full live width 12.23 in).** Single horizontal 1.5 px `INK` line, no box, no top/right spine, no minor ticks. Axis title below-right in LABEL: `Length (log₁₀ scale)`. Decade ticks and labels, left→right: `1 µm · 10 µm · 100 µm · 1 mm · 10 mm · 100 mm`; axis range 0.5 µm → 200 mm. Five markers sit on the line as 0.10 in `INK` squares, each with a two-line ANNOTATION label beneath:

| Position | Marker label (line 1 / line 2) |
|---|---|
| 0.765 µm | `BF pixel 0.765 µm/px` / `landmark-fit calibration` |
| 1.30 µm | `Laser spot Ø 1.30 µm` / `1.22·λ/NA, λ 532 nm, NA 0.50` |
| bracket, 7 µm → placeholder | `One cell ≥ 40 µm²` / `debris cutoff; extent [PLACEHOLDER — presenter to supply]` |
| 10 mm | `Coverslip 10 × 10 mm` / `glued to a slide = the sample` |
| ~100 mm | `24-well plate A1…D6` / `footprint [PLACEHOLDER — presenter to supply]` |

The cell marker is a bracket, not a point: a 1 px `INK` horizontal span with tick ends, left end anchored at the verified 40 µm² debris floor, right end open with a small dashed continuation into the placeholder.

Between the 1.30 µm and 10 mm markers, a single thin `INK-2` span line above the axis labelled `≈ 7 700× (derived)`.

**Bottom-left note block (y 5.55 → 6.35, 7 columns).** Three ANNOTATION lines, `INK-2`, no bullets, no box.

**Locator inset, bottom-right, 2.60 × 0.52 in**, per §5: 18-segment rail, active segment filled `SOFTWARE` `#46618C` with a 1 px `INK` outline, caption `S01 · BENCH`. *(Designer: confirm the exact stage index against the canonical S1–S18 rail in F19 before export.)*

**TAKEAWAY strip, y 6.65, height 0.45 in.** 3 px left rule in `RAMAN-532` `#17A81A` (the figure's dominant semantic colour — the measurement is the point), then the takeaway sentence in HEAD weight 600, `INK`.

**Color & style application**

- `BF` `#8C9196` stroke / `#E9EBEE` fill — plate body and wells, the coverslip slab, the microscope slide, the highlighted well. The substrate is label-free imagery's colour and nothing else here is grey-blue.
- `HUMAN` `#A8623C` — the glue beads only. Gluing is the manual bench act that makes revisits possible; this is the one human touch in the figure.
- `INSTRUMENT` `#3A3F45` — the objective trapezoid only.
- `CELL-EDGE` `#E8B10A` — every cell boundary (2 px closed outline, never a fill), in Tile B, Tile C and the boundary fragment in Tile D.
- `NUCLEUS` `#00A6C0` — the single nucleus ellipse in Tile C, 1.5 px stroke, 18 % tint fill. Appears once so it can never be confused with `FIX` teal.
- `RAMAN-532` `#17A81A` — the five acquired points (filled disks, no stroke) and the to-scale spot in Tile D (filled disk + 1 px `PAPER` halo). The 3.0 µm lattice ring is the same green, **dashed**, = planned/candidate state.
- `INK` `#1F2937` — axis line, decade ticks, tier markers, takeaway. `INK-2` `#5B6572` — leader lines, dimension lines, every unit, every annotation, every `[PLACEHOLDER …]` string. `RULE` `#C7CDD6` — panel borders and the BF-pixel grid. `PANEL` `#F5F7FA` — tile fills.
- Motifs reused verbatim: **coverslip cross-section (§6.5)**, **cell glyph (§6.1, pHDF variant)**, **nucleus glyph (§6.2)**, **laser-spot glyph (§6.3, to-scale variant with its dimension line)**.
- No `FL1`/`FL2`, no `SIG`, no `PROBLEM`, no `FIX` anywhere in this figure. No gradient, no shadow, no isometric projection — the cross-section is strictly orthographic.
- Dark variant: swap base tokens only; hues keep their hue and take the dark-column values (`RAMAN-532` → `#3FD13F`, `CELL-EDGE` → `#F5C534`, `NUCLEUS` → `#2FC7DD`, `HUMAN` → `#D08A62`, `INSTRUMENT` → `#8B949E`, `BF` stroke → `#9AA3AC` / fill `#232A32`).

**Annotations & callouts**

- Title: `What one sample physically is: plate → well → glued coverslip → cell → 1.3 µm laser spot`
- Tile headings: `Plate` · `One well = one sample` · `One cell` · `One measurement`
- Tile A: `24-well plate · A1…D6` and, on the highlighted well, `1 well = 1 coverslip`
- Tile B: `10 mm` (dimension line) · `Coverslip glued to a microscope slide` · `Glue` (leader to a bead) · `Objective` (leader to the trapezoid)
- Tile C: `5 points/cell (config default) · 2.56 measured` · `Nucleus ≈ 8.7 % of cell area` · `not to scale`
- Tile D: `Ø 1.30 µm` (dimension line) · `1 BF pixel = 0.765 µm` · `Lattice pitch 3.0 µm ≥ 2× spot` · `to scale`
- Axis title: `Length (log₁₀ scale)`; ticks `1 µm` `10 µm` `100 µm` `1 mm` `10 mm` `100 mm`
- Span callout: `≈ 7 700× (derived)`
- Marker labels: exactly the table above, including both `[PLACEHOLDER — presenter to supply]` strings.
- Note block, three lines:
  `Fixed frame — the same brightfield file is reused every visit; cell identity, outlines and masks are invariant in BF-pixel space. Only the pixel→stage transform and focal Z are re-fitted.`
  `Blanks — 10 cell-free negative-control spots per session, ≥ 30 µm from any cell centroid.`
  `Objective — NA 0.50 (20× Zeiss EC Epiplan-Neofluar) per config; a second repo session assumes NA 0.55 (50×) and NA is not persisted. Confirm before publication.`
- Locator caption: `S01 · BENCH`
- Takeaway strip: `The sample is a 10 × 10 mm coverslip glued to a slide and the measurement is a 1.30 µm spot — nearly four decades apart — so one cell gets a handful of points, never a map.`

**Deliberately omitted**

- Well growth area (~1.9 cm²) — asserted but registered as unconfirmed (Gap 29), so it would be an unlabelled guess on an axis.
- Cell-culture medium volume, FBS/pen-strep composition and seeding density — real and verified, but they belong to F-plate-map figures; they are not lengths.
- Fluorescence and Raman spectra — this figure is geometry only; adding a channel would drag in `FL1`/`FL2` and break the one-takeaway rule.
- Perspective/isometric plate rendering — banned by the flat-only principle and it would destroy the to-scale reading of Tile D.
- The full 4 × 6 stain/dose plate legend — that is F-plate-map's job; here the plate is a locator, not a design.

**Data / assets needed**

Fully schematic — no micrographs required, and none should be used (a real crop would break the to-scale spot panel). The presenter must supply exactly two numbers before this slide is shown: (1) the **24-well plate outer footprint** in mm, and (2) a **typical cell extent in µm** for the cell tier (the repo has median cell area 4192 px² at `RESEARCH_NOTEBOOK.md:1322-1324` but two candidate µm/px calibrations, so it cannot be converted unambiguously). The presenter must also confirm the **objective/NA actually used** — the wet-lab protocol still carries `[FILL IN: objective — config has 20×/0.5]` at `docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md:52`. Everything else is already pinned in `configs/config.yaml:22-24,128,178-184,197-202`, `src/raman/session/experiment.py:12-13`, `src/raman/targeting/targeting_registration.py:65-76` and `docs/superpowers/specs/2026-07-15-cross-session-reacquisition-design.md:46-47,62-66`.

**Prompt for a graphics AI**

Draw a flat, 2D, 16:9 scientific slide (13.333 × 7.5 in) on white `#FFFFFF`, Inter font, no shadows, no 3D, no icons. Title top-left in dark `#1F2937`: "What one sample physically is: plate → well → glued coverslip → cell → 1.3 µm laser spot"; "EXPERIMENT" small grey `#5B6572` top-right. Top half: four bordered light-grey `#F5F7FA` panels left to right — (1) a 4×6 grid of plain circles labelled A–D / 1–6 with one well highlighted, captioned "1 well = 1 coverslip"; (2) an orthographic side cross-section: a wide grey `#8C9196` slab (slide), a thinner slab on top (coverslip) with small brown `#A8623C` glue beads at each end, three flat amber-outlined `#E8B10A` cells on its surface, a dark `#3A3F45` trapezoid objective above, dimension line "10 mm"; (3) one elongated amber-outlined cell containing a small cyan `#00A6C0` ellipse and five filled green `#17A81A` dots, captioned "5 points/cell · 2.56 measured"; (4) a faint pixel grid with one filled green `#17A81A` disk spanning 1.7 pixels, dimension line "Ø 1.30 µm", captioned "to scale". Thin grey leader lines drop from each panel to a single horizontal logarithmic axis across the lower half, ticked "1 µm, 10 µm, 100 µm, 1 mm, 10 mm, 100 mm", with square markers labelled "BF pixel 0.765 µm/px", "Laser spot Ø 1.30 µm", "One cell ≥ 40 µm²", "Coverslip 10 × 10 mm", "24-well plate A1…D6", and a span callout "≈ 7 700× (derived)". Bottom strip: a 3 px green left rule and the sentence "The sample is a 10 × 10 mm coverslip glued to a slide and the measurement is a 1.30 µm spot — nearly four decades apart — so one cell gets a handful of points, never a map."

---

### F10 — The pHDF/H₂O₂ senescence plate: dose by row, harvest day by half, stain by column

**Section:** Experiment · **Priority:** core · **Type:** 4×6 plate map annotated with the confound each arm removes, plus a per-coverslip harvest timeline beneath

**Why this figure exists**

Every audience for this work asks the same two questions within the first five minutes: *what are the conditions and controls?* and *how do you know the fluorescence label is trustworthy?* This plate answers both in one picture, and it is the single clearest piece of evidence that the project is a multi-stain **platform** rather than a viability study — the plate deliberately carries a senescence stain and a Live/Dead stain as two independent readouts, on separate coverslips, because all available stains are blue. Without the figure a presenter has to narrate a 4×6 table out loud, and the audience never sees that each arm was chosen to retire exactly one named confound. The harvest ordering underneath is not decoration: these are live-cell stains, so a listener who assumes the standard "fix, then stain" immunofluorescence order will silently conclude the labels are destroyed. Finally, the protocol is dated 2026-06-29 and still carries unfilled `[FILL IN]` fields — showing them as explicit placeholders is more credible than a slide that looks finished and isn't.

**The one takeaway**

*Each arm on this plate retires exactly one confound — and because the stains are live-cell, stain-then-fix is the only order that keeps the label.*

**What it must show**

All facts below verified against `docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md` unless flagged.

- **Plate:** one 24-well plate; each well holds one **10 × 10 mm glass coverslip**; **50,000 pHDF passage 4** per well in **~1.5 mL complete DMEM (10 % FBS, 1 % pen-strep)** (protocol:3, :46).
- **Rows = H₂O₂ dose (µM):** A = 0 (control) · B = 50 · C = 100 · D = 200 (protocol:17).
- **Halves = harvest day:** columns 1–3 → **Day 3**; columns 4–6 → **Day 5** (protocol:18).
- **Columns within each half = stain arm:** col 1/4 **Unstained** · col 2/5 **Senescence** · col 3/6 **Live/Dead** (protocol:19).
- **Well ids A1…D6**, matching the app's plate model: `PLATE_ROWS = "ABCD"`, `PLATE_COLS = range(1, 7)` (`src/raman/session/experiment.py:12-13`).
- **n = 24 coverslips, one per (dose × stain × day), NO replicate within the plate** (protocol:28).
- **Arm roles, verbatim intent from the protocol's §1 table** (protocol:31–38): untreated row A vs treated = the induction effect · Unstained = clean Raman with no dye contribution + the stain-artifact baseline · Senescence = the per-cell ML ground-truth label · Live/Dead = the death fraction, because H₂O₂ both senesces and kills · dose gradient = graded labels + dose-response · Day 3 vs Day 5 = onset/trajectory.
- **The structural constraint:** "All stains are blue → one stain per coverslip"; senescence-labelled coverslips therefore have **no per-cell viability** (protocol:40).
- **Per-coverslip order at harvest** (protocol:127–139): stain **live** cells → wash (PBS) → fix **2 % PFA** → wash back to PBS / mount → image **fluorescence + brightfield** → **Raman acquisition**. The protocol's own words: "Order matters: these are live-cell stains, so stain while alive, THEN fix" (protocol:129).
- **Plate-level day rail:** Day −1 seed · Day 0 dose (record exact time) · Day 3 harvest cols 1–3 (12 coverslips) · Day 5 harvest cols 4–6 (12 coverslips) (protocol:118–123).
- **Coverslip label format:** `dose · stain · day`, e.g. `D200_Sen_d5` (protocol:141). An **asymmetric corner mark** records orientation for registration (protocol:137).
- **Fixed instrument fact:** laser **532 nm** (protocol:52, :147).
- **Unfilled protocol fields — must appear literally as `[PLACEHOLDER — presenter to supply]`:** senescence reagent identity (protocol:49, :133) · stain concentration + incubation (protocol:132) · 2 % PFA fixation time (protocol:136, doc suggests "~10–15 min RT — confirm", i.e. still unconfirmed) · Raman power · integration time · map step size (protocol:147) · objective (protocol:52, :147 — config's `20×/0.5` belongs to a *different, prior Huh7 area scan*, `configs/config.yaml:20-23`, and must not be presented as this plate's value).
- **Run status:** no result for this plate appears anywhere in `RESEARCH_NOTEBOOK.md` (grep-verified: only two incidental mentions, neither a result). Status chip reads `[PLACEHOLDER — presenter to supply]`.
- *Corrections made to the supplied research material:* (a) the "repeat the whole plate, replicate-day 2 = held-out test" rule is protocol **§10** (:179–185), not §9; (b) the protocol's own line 28 cross-references "§9" for that reason and is off by one section — a doc typo, not a design change; (c) `20×/0.5 NA` is a config value for the Huh7 reference scan, **not** a confirmed setting for this plate.

**Layout**

Two body panels above, one full-width band below. Reading order A → B → C.

- **TITLE band** (y 0.45–1.20 in): title at left margin, one line; section tag `EXPERIMENT` right-aligned on the same baseline in ANNOTATION caps `INK-2`; `F10` in ANNOTATION mono `INK-2` directly above it.
- **Panel A — the plate map** (~52 % of body area). Columns 1–8 of the 12-column grid: x = 0.55 → 8.65 in, y = 1.30 → 4.90 in. No panel border; `PANEL` fill only.
  - Plate outline: a 1 px `RULE` rectangle enclosing the 24 wells, with the **A1 corner clipped at 45°** (the real plate's orientation notch). Orthographic top view, flat, no bevel.
  - Wells: circles, Ø 0.52 in, column pitch 1.24 in, row pitch 0.68 in — 6 across, 4 down. Well id (`A1` … `D6`) centred inside each in JetBrains Mono ANNOTATION, `INK`.
  - Left of the plate, a 0.90 in dose header column: four chips, each a small square filled from the neutral value ladder (light→dark = low→high dose) with the dose beside it in LABEL: `A · 0 µM (control)`, `B · 50 µM`, `C · 100 µM`, `D · 200 µM`. Vertical axis title, rotated 90°, ANNOTATION `INK-2`: `H₂O₂ dose (µM)`.
  - Above the plate, two HEAD labels centred over their halves: `Harvested Day 3` (over cols 1–3) and `Harvested Day 5` (over cols 4–6), each with `(n = 12 coverslips)` in ANNOTATION `INK-2` beneath. A single 2 px `RULE` vertical divider runs the full plate height between column 3 and column 4.
  - Directly beneath each column, LABEL text: `1 Unstained`, `2 Senescence`, `3 Live/Dead`, `4 Unstained`, `5 Senescence`, `6 Live/Dead`.
  - One ANNOTATION line under the whole plate: `Each well = one 10 × 10 mm glass coverslip · 50,000 pHDF P4 · ~1.5 mL complete DMEM`.
- **Panel B — arm ledger + unset fields** (~22 %). Columns 9–12: x = 8.95 → 12.78 in, y = 1.30 → 4.90 in. `PANEL` fill, 1 px `RULE` border, 0.18 in inner padding.
  - HEAD: `Each arm retires one confound`. Then six single-line LABEL rows, each preceded by a 0.16 in colour chip matching that arm's well fill (rows 4–6 use a small neutral tick instead of a chip):
    1. Unstained (1, 4) — dye contribution + stain-artifact baseline
    2. Senescence (2, 5) — the per-cell ML label
    3. Live/Dead (3, 6) — death fraction (H₂O₂ kills as well as senesces)
    4. Row A vs B–D — the induction effect
    5. Dose A→D — graded labels, dose-response
    6. Day 3 vs Day 5 — onset / trajectory
  - A 1 px `RULE` divider, then HEAD: `Unset in the protocol`, followed by five ANNOTATION rows, each `field … [PLACEHOLDER — presenter to supply]` in `INK-2`.
- **Panel C — the per-coverslip chain** (~26 %). x = 0.55 → 10.08 in, y = 5.16 → 6.55 in.
  - Top 0.30 in: a plate-level day rail — one 1 px `RULE` horizontal line with four ticks labelled in ANNOTATION: `Day −1 seed`, `Day 0 dose`, `Day 3 harvest cols 1–3`, `Day 5 harvest cols 4–6`.
  - Below it, five step boxes left→right, each ~1.62 in wide × 0.62 in tall, `PANEL` fill, 1 px `RULE` border, a 4 px left accent bar (actor colour), joined by 2 px solid `INK` causality arrows with filled triangular heads.
  - At the far left of the chain, one small coverslip token: a 0.34 in square, 1.5 px `BF` stroke, with one corner clipped (the asymmetric orientation mark), captioned `1 of 24`.
  - Beneath the chain, a 2 px dashed `PROBLEM` arrow running **right-to-left** from the Fix box back to the Stain box, with a `✕` at its midpoint, plus a `PROBLEM` badge and one line of `PROBLEM` text.
- **Locator inset** (bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge 0.10 in above the takeaway strip): 18-segment rail, the three `BENCH` segments filled `SOFTWARE` with a 1 px `INK` outline, caption `S01–S03 · BENCH`. *(If F19's master rail numbers the phases differently, use F19's numbers — the phase name `BENCH` is the binding part.)*
- **TAKEAWAY strip** (y 6.65–7.10 in): 3 px left rule in `FL1` `#2E74D9`, then the takeaway sentence in HEAD weight 600, `INK`.

**Color & style application**

- **Unstained wells (cols 1, 4)** → `BLANK`: no fill, 1.5 px `#5B6572` **dashed** outline. Emptiness *is* the encoding — this is the negative control and the system already reserves that treatment for it.
- **Senescence wells (cols 2, 5)** → `FL2` `#C24BB8` at 35 % tint fill with a 1 px `#C24BB8` border (the fluorescence-tile motif, scaled to the well). FL2 = "any second/other stain readout in the multiplex", which is exactly what a senescence stain is on this platform.
- **Live/Dead wells (cols 3, 6)** → `FL1` `#2E74D9` at 35 % tint fill with a 1 px `#2E74D9` border. FL1 is hard-reserved for the live/dead stain (Fixable Blue), so this is its literal meaning, not a borrowed hue.
- **Dose ladder (rows A→D)** → `NEUTRAL-1 #DDE1E7` → `NEUTRAL-2 #BFC6CF` → `NEUTRAL-3 #98A1AC` → `NEUTRAL-4 #6B7480`, value order only. Dose is continuous but non-semantic in the palette, so it gets the neutral ladder plus a written µM value on every row — never a hue.
- **Plate outline, day divider, ledger rules, day rail** → `RULE` `#C7CDD6`. **All type** → `INK` `#1F2937`; units, provenance, placeholders and the "n = 12 coverslips" counts → `INK-2` `#5B6572`.
- **Chain accent bars** → `HUMAN` `#A8623C` for Stain / Wash / Fix (bench steps a person does) and `INSTRUMENT` `#3A3F45` for Image FL + BF and Raman. Arrows between steps are `INK` causality arrows (this step *enables* that one).
- **Forbidden ordering** → `PROBLEM` `#C0392B`, 2 px dashed, `✕` at midpoint, plus the `PROBLEM` badge (0.26 in filled rounded square, white `!`).
- **Coverslip token** → `BF` stroke `#8C9196`, no fill.
- **Motifs reused:** fluorescence-tile (well fills), coverslip token derived from the coverslip cross-section motif, dataflow/causality arrow rules, problem badge, struck-out forbidden path, build/status-free ledger rows, locator inset.
- **Redundant encoding:** every stain arm carries fill state (empty-dashed / magenta-tint / blue-tint) **and** a written column label **and** a fixed column position — colour alone never carries the arm. Greyscale-safe: the three fills are empty, 35 % magenta (L* ≈ 55 base) and 35 % blue (L* ≈ 50 base), separated further by the dashed vs solid border.
- Dark variant: swap `PAPER`/`PANEL`/`RULE`/`INK`/`INK-2`/`NEUTRAL-1..4` and each semantic hue to its dark-column value; dash patterns, fills, geometry unchanged.

**Annotations & callouts**

- Title: `The pHDF/H₂O₂ senescence plate: dose by row, harvest day by half, stain by column`
- Section tag: `EXPERIMENT` · Figure id: `F10`
- Half heads: `Harvested Day 3` / `Harvested Day 5`; sub-line each: `(n = 12 coverslips)`
- Row chips: `A · 0 µM (control)` · `B · 50 µM` · `C · 100 µM` · `D · 200 µM`; axis title `H₂O₂ dose (µM)`
- Column labels: `1 Unstained` `2 Senescence` `3 Live/Dead` `4 Unstained` `5 Senescence` `6 Live/Dead`
- Under plate: `Each well = one 10 × 10 mm glass coverslip · 50,000 pHDF P4 · ~1.5 mL complete DMEM (10 % FBS, 1 % pen-strep)`
- Under plate, second line: `24 coverslips, one per (dose × stain × day) — no replicate within the plate`
- Constraint callout, set on its own line under the plate in LABEL `INK`: `All stains are blue → one stain per coverslip. Senescence coverslips carry no per-cell viability.`
- Panel B head: `Each arm retires one confound`
- Panel B rows: `Unstained (1, 4) — dye contribution + stain-artifact baseline` · `Senescence (2, 5) — the per-cell ML label` · `Live/Dead (3, 6) — death fraction; H₂O₂ kills as well as senesces` · `Row A vs B–D — the induction effect` · `Dose A→D — graded labels, dose–response` · `Day 3 vs Day 5 — onset / trajectory`
- Panel B second head: `Unset in the protocol`
- Panel B placeholder rows (literal): `Senescence reagent — [PLACEHOLDER — presenter to supply]` · `Stain conc. + incubation — [PLACEHOLDER — presenter to supply]` · `2 % PFA fixation time (min) — [PLACEHOLDER — presenter to supply]` · `Laser power (mW) — [PLACEHOLDER — presenter to supply]` · `Integration time (s) · step size (µm) — [PLACEHOLDER — presenter to supply]`
- Day rail ticks: `Day −1 seed` · `Day 0 dose` · `Day 3 harvest cols 1–3` · `Day 5 harvest cols 4–6`
- Chain steps (box titles LABEL, sub-lines ANNOTATION):
  1. `Stain — LIVE cells` / `[PLACEHOLDER — presenter to supply] conc. + incubation`
  2. `Wash` / `PBS`
  3. `Fix` / `2 % PFA, [PLACEHOLDER — presenter to supply] min → back to PBS`
  4. `Image FL + brightfield` / `one blue channel + BF → the platform's inputs`
  5. `Raman acquisition` / `532 nm · power, integration, step size [PLACEHOLDER — presenter to supply]`
- Coverslip token caption: `1 of 24 · corner mark = orientation · label D200_Sen_d5`
- Struck-out arrow: badge `!` + `Fix first destroys the live-cell label` in `PROBLEM`
- Chain footer, ANNOTATION `INK-2`: `Settings identical across all 24 coverslips so spectra are comparable · step size ≤ ~0.6 µm for organelle-scale detail`
- Provenance line, ANNOTATION `INK-2`, bottom-left above the takeaway: `Source: docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md §1, §5, §6, §7 · run status [PLACEHOLDER — presenter to supply]`
- Takeaway: `Each arm on this plate retires exactly one confound — and because the stains are live-cell, stain-then-fix is the only order that keeps the label.`

**Deliberately omitted**

- The H₂O₂ dilution arithmetic (10 mM working stock, 150/300/600 µM 3× spikes, protocol §3) — it is bench-card detail that adds six numbers without changing the design claim.
- The Phase 0 dose-find pilot at 0/50/100/200/400 µM (protocol §4) — a separate, prior experiment; it deserves its own slide, not a corner of this one.
- The ML split rule and the covariate list (protocol §9–10) — downstream of the plate and covered by the batch/leakage figures.
- The eight-step platform run inside the app (Targeting Setup → segment → export → gate, protocol §8) — the pipeline section owns it; here the chain stops at "Raman acquisition".
- Realistic plate rendering (recessed well shadows, meniscus, perspective) — the visual system is flat-orthographic only, and depth would buy nothing.

**Data / assets needed**

None from a dataset — the figure is fully constructible from `docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md` (§1 design table, §5 timeline, §6 harvest chain, §7 acquisition) plus `src/raman/session/experiment.py:12-13` for the well-id keyspace. The presenter must supply, from the bench, the six unfilled protocol values listed in Panel B **and** the plate's run status (planned / running / complete) — no result for this plate exists in `RESEARCH_NOTEBOOK.md`. Optional but strong: if the plate has been run, one 0.6 in brightfield crop of a Day-5 200 µM coverslip could sit beside the day rail; leave it out entirely rather than substitute a Huh7 image.

**Prompt for a graphics AI**

Draw a flat, orthographic 16:9 slide (13.333 × 7.5 in), white `#FFFFFF` background, Inter typeface, no shadows or gradients. Top-left title in 28 pt: "The pHDF/H₂O₂ senescence plate: dose by row, harvest day by half, stain by column"; top-right "F10" and "EXPERIMENT" in 13 pt `#5B6572`. Left two-thirds: a 4×6 top-view 24-well plate, thin `#C7CDD6` outline with the A1 corner clipped, wells as 0.52 in circles labelled A1–D6 in mono 13 pt `#1F2937`. Columns 1 and 4 are unfilled with 1.5 px dashed `#5B6572` outlines (Unstained); columns 2 and 5 filled 35 % `#C24BB8` with a thin `#C24BB8` border (Senescence); columns 3 and 6 filled 35 % `#2E74D9` with a thin `#2E74D9` border (Live/Dead). Row chips left of the plate step light-to-dark grey `#DDE1E7`→`#BFC6CF`→`#98A1AC`→`#6B7480` labelled "A · 0 µM (control)", "B · 50 µM", "C · 100 µM", "D · 200 µM". A 2 px grey divider splits columns 3 and 4 under 20 pt heads "Harvested Day 3" and "Harvested Day 5". Right third: a light `#F5F7FA` ledger, "Each arm retires one confound", six one-line rows with matching colour chips, then "Unset in the protocol" with five rows reading "[PLACEHOLDER — presenter to supply]" in `#5B6572`. Bottom band: five boxes joined by solid `#1F2937` arrows — Stain (LIVE cells), Wash, Fix (2 % PFA), Image FL + brightfield, Raman acquisition — the first three with a 4 px `#A8623C` left bar, the last two `#3A3F45`; beneath, a dashed `#C0392B` arrow pointing backwards from Fix to Stain with an ✕ and the words "Fix first destroys the live-cell label". Bottom strip: 3 px `#2E74D9` rule, then in 20 pt "Each arm on this plate retires exactly one confound — and because the stains are live-cell, stain-then-fix is the only order that keeps the label."

---

> **REVISION: MERGE→F05** — Both price the 11-hour raster against targeted acquisition. One cost figure, and it is the x-axis G05 depends on.

### F11 — Why we stopped area-scanning: one 11-hour map versus targeted multi-point acquisition

**Section:** Experiment · **Priority:** core · **Type:** before/after explainer card with the pilot acquisition parameters on the left and the targeted point model on the right

**Why this figure exists**
Every confocal-Raman audience asks the same question in the first two minutes: why not just raster the field and be done? This figure answers with the project's own retired pilot rather than an argument — a real 82 × 82 map over a single 300 × 300 µm field, 5 accumulations × 1 s per spot, ~11 h of instrument time (`configs/config.yaml:24`), of which the vast majority of spectra are pure glass. It also explains the shape of the data model everyone downstream depends on: the pilot reader was structurally the only component in the codebase that assumed one spectrum per cell (`RESEARCH_NOTEBOOK.md:5927-5929`), and killing it is what makes multi-point-per-cell — and therefore the per-point FL, nuclear-vs-cytoplasm and sensor-placement experiments — possible at all. Without this slide the audience hears "we sample a few points per cell" as a compromise instead of an enabling decision, and the honest cost (2.56 points/cell measured, against a configured default of 5) never gets stated out loud, which is exactly the gap the sampling-budget experiment exists to size.

**The one takeaway**
*Eleven hours of raster bought one spectrum per cell across a single 300 × 300 µm field; targeted `c{id}_p{k}` acquisition buys several spectra per cell across a whole coverslip — at a measured 2.56 points per cell.*

**What it must show**

Left panel — PILOT AREA SCAN (retired 2026-07-10):
- Sub-head: `Huh7 · session 2026-05-25 · retired 2026-07-10` — cell line and date from `configs/config.yaml:20-21`; retirement date from `RESEARCH_NOTEBOOK.md:5921`.
- A to-scale square field labelled `300 × 300 µm` filled with a regular acquisition lattice, `82 × 82 points` (`configs/config.yaml:24`).
- `6,724 spectra` — DERIVED, 82 × 82; the design spec independently writes "~6700 spectra, the vast majority of which are pure glass / background" (`docs/superpowers/specs/2026-05-27-targeted-raman-acquisition-design.md:14-16`).
- `3.66 µm raster pitch` — DERIVED, 300 µm / 82 under the stated `extent_over_size` convention (`configs/config.yaml:32`). Show it in a zoom callout against the true laser-spot size so the undersampling is visible.
- `5 accumulations × 1 s = 5 s per spot` and `~11 h acquisition` (`configs/config.yaml:24`).
- `532 nm · Zeiss EC Epiplan-Neofluar DIC 20×/0.5 · 1024 detector channels` (`configs/config.yaml:22-23, 31`).
- The structural limitation, drawn: many pixels inside one cell collapse to **one** spectrum per cell; the pilot reader "was the only component that assumed one spectrum per cell — it could not represent the multi-point model at all" (`RESEARCH_NOTEBOOK.md:5927-5929`).

Right panel — TARGETED MULTI-POINT (current):
- Sub-head: `Cell line [PLACEHOLDER — presenter to supply]` — the ML/per-point session's line is NOT verifiable in the repo; its cells were measured as spindly, bounding-box aspect ratio median 1.50 / p90 2.75, explicitly **not** round Huh7 (`RESEARCH_NOTEBOOK.md:1320-1322`). Do not label this panel Huh7.
- The same-scale field with only cell-resident points: `points_per_cell = 5` — centre first, then a shape-adaptive spread for within-cell gradients (`configs/config.yaml:180-181`).
- Point naming `c{id}_p{k}` in mono, centre point first (`src/raman/targeting/targeting_export.py:79, 88`).
- Negative controls: `blank_count = 10` blanks per session, `≥ 30 µm from any cell centroid` (`configs/config.yaml:179, 184`).
- Two gating/robustness constants worth one line: `min_cell_area_um2 = 40.0` debris cutoff and `centroid_erosion_px = 2` (`configs/config.yaml:178, 186`).
- The data model, drawn: each cell reduces to the **mean of its sub-points** while **every** individual point spectrum is retained in `art["point_spectra"]` (`src/raman/session/pointlist_results.py:92-200`; `RESEARCH_NOTEBOOK.md:5934-5939`).
- Honest-cost chip (OPEN status): `2.56 points/cell measured — default is 5` (`RESEARCH_NOTEBOOK.md:4147, 4164`), with `5,239 measured points`, and `36 % of measured cells (737/2,051) hold exactly one point; 212 hold exactly five` (`RESEARCH_NOTEBOOK.md:4232-4237`).

Shared acquisition-time bar:
- Measured bar: `~11 h` (`configs/config.yaml:24`).
- Integration-only floor for the same run: `9.3 h` — DERIVED, 6,724 spots × 5 s = 33,620 s, using the model `time_per_spot = integration_s × accumulations` which excludes stage-move, CCD-readout and refocus overhead and is "an honest lower bound on wall-clock, not a wall-clock prediction" (`src/raman/core/acquisition_time.py:4-13`).
- Targeted bar: `~1 h projected` — this is a 2026-05-27 design-time projection ("~1 h / N×100 cells with longer per-cell integration", `docs/superpowers/specs/2026-05-27-targeted-raman-acquisition-design.md:22`), **not** a measured time. Draw it as projected, not measured. A measured targeted wall-clock is `[PLACEHOLDER — presenter to supply]`.

**Layout**
Canvas 13.333 × 7.5 in, 16:9. TITLE band top-left: "Why we stopped area-scanning: one 11-hour map versus targeted multi-point acquisition", section tag `EXPERIMENT` right-aligned on the same baseline, `F11` in ANNOTATION mono above it. BODY runs y = 1.30 → 6.00 in (the shared time bar takes 6.00 → 6.55 in).

Body is a 6 + 6 column split with a 0.30 in gutter; both panels are `PANEL` fill, 1 px `RULE` border, inner padding 0.18 in. Panel letters `A` and `B` sit outside each panel's top-left corner.

Panel A (left, columns 1–6, ≈45 % of body area):
- Row 1 (0.35 in): panel head `PILOT AREA SCAN` in HEAD caps, sub-head `Huh7 · 2026-05-25 · retired 2026-07-10` in ANNOTATION `INK-2`.
- Row 2 (≈2.4 in tall): a square to-scale field, 2.30 × 2.30 in, drawn as a plain square with a horizontal dimension line beneath labelled `300 µm`. It is filled edge-to-edge with a fine regular dot lattice (draw ~40 × 40 dots as a visual stand-in — the panel states the true 82 × 82 in text; do not attempt 6,724 marks). Three cell glyphs (Huh7 form, near-circular, aspect ≈1.1) sit on the field so the reader sees that most lattice dots miss every cell. One 0.55 in circular zoom callout, leader-lined to the field, shows five true-relative-size laser spots at 3.66 µm pitch with a dimension line `3.66 µm pitch` and, beside it, one disk at `Ø 1.3 µm` for scale.
- Row 3 (≈0.85 in): the collapse strip. One cell glyph → a fan of ~9 thin dataflow arrows converging → a single spectrum sparkline. A problem badge sits at its top-left. Reading: many pixels in, one spectrum out.
- Row 4 (≈1.0 in): a 6-row two-column parameter table, hairline `RULE` rules, no outer box. Rows: `Field`, `Grid`, `Pitch (derived)`, `Exposure`, `Spectra (derived)`, `Wall clock`.

Panel B (right, columns 7–12, ≈45 %): mirrors A row-for-row so the eye can diff them.
- Row 1: `TARGETED MULTI-POINT` / `Cell line [PLACEHOLDER — presenter to supply]`.
- Row 2: an identical 2.30 × 2.30 in square with the same `300 µm` dimension line and the same three cell glyphs in the same positions — but now the only marks are ≤5 filled points inside each cell plus two dashed blank rings out on bare glass, one with a `≥ 30 µm` dimension line to the nearest centroid. Emptiness carries the argument.
- Row 3: the retention strip. One cell glyph with 5 points → five short sparklines → a bracket to `per-cell mean` (solid) with a parallel bracket to `all points retained` in mono `art["point_spectra"]`. Same footprint as A's collapse strip.
- Row 4: 6-row table. Rows: `Points/cell`, `Naming`, `Blanks`, `Blank distance`, `Debris cutoff`, `Per-cell value`.
- The honest-cost chip sits at the panel's bottom-right corner, 2.6 × 0.42 in, overlapping nothing.

Shared time bar (y = 6.05 → 6.50 in, spanning left margin to x = 9.30 in, i.e. columns 1–9): a single horizontal axis, `Acquisition time (h)`, linear, 0 → 12, ticks at 0, 3, 6, 9, 12 only. Three stacked bars, 0.10 in tall, 0.09 in apart: `Pilot, measured — ~11 h` (solid), `Pilot, integration only — 9.3 h (derived floor)` (thin, inset under the first), `Targeted — ~1 h projected, not measured` (hatched). Each bar is labelled at its right end; no legend.

LOCATOR INSET bottom-right (2.60 × 0.52 in, right edge on the right margin, bottom edge 0.10 in above the takeaway strip): 18-segment rail with the ACQUIRE phase run active; caption `S[PLACEHOLDER — presenter to supply] · ACQUIRE` (the stage index must match the F19 master rail).

TAKEAWAY strip from y = 6.65 in, 0.45 in tall, 3 px left rule in `RAMAN-532`.

Reading order: A head → A field → A collapse strip → B field → B points strip → time bar → takeaway.

**Color & style application**
- `RAMAN-532` `#17A81A` — every acquisition mark on both sides, because every one of them is a 532 nm laser landing. Panel A's raster lattice is drawn as `RAMAN-532` dots at 35 % opacity (a dense field of acquired points); Panel B's points are full-opacity filled `RAMAN-532` disks with a 1 px `PAPER` halo (acquired state, §2.2). Sparklines are 1.5 px `RAMAN-532` polylines (motif 4). The takeaway rule is `RAMAN-532`.
- `BLANK` (no fill, `#5B6572` dashed 1.5 px) — the two blank negative-control spots in Panel B. Emptiness is the encoding; do not tint them.
- `CELL-EDGE` `#E8B10A` — the six cell glyphs' 2 px outlines only, identical in both panels (motif 1, Huh7 near-circular form). Never a fill.
- `BF` fill `#E9EBEE` — inside the cell glyphs and as the field square's fill in both panels (bare coverslip / label-free imagery).
- `PROBLEM` `#C0392B` — the problem badge on Panel A's collapse strip, and the `✕` on the struck-out dashed arrow marking "cannot represent multi-point" (motifs 7, 8). Confined to badges and a struck-out path, never a same-shape sibling of a green mark (deuteranopia rule §3).
- The honest-cost chip uses the OPEN variant of the problem badge: `PANEL` fill with a 1.5 px `PROBLEM` outline (§6.9) — an acknowledged gap, not a defect.
- `INSTRUMENT` `#3A3F45` — the two pilot time bars (instrument time). The projected targeted bar is `NEUTRAL-3` `#98A1AC` with a vertical hatch and a dashed `INK-2` outline (vertical hatch = planned/not measured, §3).
- `INK` `#1F2937` type and dimension arrows; `INK-2` `#5B6572` for units, derivations, the `not to scale` notes and the sub-heads; `RULE` `#C7CDD6` for the table hairlines and panel borders; `NEUTRAL-1` `#DDE1E7` for the inactive locator segments, `SOFTWARE` `#46618C` for the active run.
- Type: Inter throughout; JetBrains Mono only for `c{id}_p{k}`, `art["point_spectra"]`, `points_per_cell`, `blank_count`. Flat only — no shadow, no 3D, no gradient anywhere (the raster's 35 % opacity is a flat tint, not a ramp).
- Dark variant: identical geometry, hatches and dashes; swap base tokens and use `#3FD13F`, `#E8695B`, `#8B949E`, `#6E7883`.

**Annotations & callouts**
- Title: `Why we stopped area-scanning: one 11-hour map versus targeted multi-point acquisition`
- Panel A head: `PILOT AREA SCAN` / sub-head `Huh7 · session 2026-05-25 · path retired 2026-07-10`
- Panel A field: `300 µm` (both dimension lines) · zoom callout `3.66 µm raster pitch (derived: 300 µm / 82)` · `Ø 1.3 µm laser spot` · field note `Most spectra land on bare glass`
- Panel A collapse strip: problem badge `!` + `Only component that assumed 1 spectrum per cell` · arrow label `~6,724 pixels → 1 spectrum per cell`
- Panel A table: `Field — 300 × 300 µm` · `Grid — 82 × 82 points` · `Pitch — 3.66 µm (derived)` · `Exposure — 5 accumulations × 1 s = 5 s/spot` · `Spectra — 6,724 (derived)` · `Wall clock — ~11 h` · footer `532 nm · Zeiss EC Epiplan-Neofluar DIC 20×/0.5 · 1024 detector channels`
- Panel B head: `TARGETED MULTI-POINT` / sub-head `Cell line [PLACEHOLDER — presenter to supply]`
- Panel B field: `300 µm` · `≥ 30 µm` (blank-to-centroid dimension line) · `Blank negative control` (on one dashed ring)
- Panel B points strip: `c{id}_p{k}, centre point first` · `Per-cell value = mean of sub-points` · `Every point retained in art["point_spectra"]`
- Panel B table: `Points/cell — 5 (centre + shape-adaptive spread)` · `Naming — c{id}_p{k}` · `Blanks — 10 per session` · `Blank distance — ≥ 30 µm from any centroid` · `Debris cutoff — 40 µm² min cell area` · `Per-cell value — mean of sub-points`
- Honest-cost chip: `OPEN — measured 2.56 points/cell (default 5); 36 % of cells hold exactly one point`
- Time bar: axis title `Acquisition time (h)` · bar labels `Pilot, measured — ~11 h` · `Pilot, integration only — 9.3 h (derived lower bound)` · `Targeted — ~1 h projected, not measured`
- Locator caption: `S[PLACEHOLDER — presenter to supply] · ACQUIRE`
- Takeaway: `Eleven hours of raster bought one spectrum per cell across one 300 × 300 µm field; targeted c{id}_p{k} acquisition buys several spectra per cell across a whole coverslip — at a measured 2.56 points per cell.`

**Deliberately omitted**
- The preprocessing chain (despike → crop [370, 3100] → arPLS 1e6 → SG(9,3) → L2) — it is identical on both sides, so it cannot explain the pivot.
- The dense-grid sensor-placement sampler (36–50+ points/cell) — it is a third sampler and belongs to the sampling-budget figure.
- Landmark registration, RMS abort and the stage↔pixel transform — upstream of the acquisition contract shown here.
- All 6,724 raster marks — a ~40 × 40 visual stand-in plus the literal count is legible; the true count is not.
- The `rng_seed = 42` / determinism constants and the focal-band export — real, but not what the takeaway rests on.

**Data / assets needed**
- Verified from the repo, no assets needed: `configs/config.yaml` (maps block lines 17–24, ingest line 31, targeting lines 178–186), `src/raman/targeting/targeting_export.py:79-88`, `src/raman/session/pointlist_results.py:92-200`, `src/raman/core/acquisition_time.py:4-18`, `RESEARCH_NOTEBOOK.md:5921-5947` (pilot removal), `:4147`, `:4164`, `:4232-4237` (2.56 points/cell and the point-count audit), `:1320-1322` (measured cell morphology), `docs/superpowers/specs/2026-05-27-targeted-raman-acquisition-design.md:14-22`.
- Presenter must supply: (a) the cell line of the targeted/ML session — not recoverable from the repo, and it is measurably not round Huh7; (b) how many cells fell inside the pilot's single 300 × 300 µm field; (c) a measured targeted-session wall-clock time, if the `~1 h` projection is to be replaced by a real number.
- Optional real imagery (both local-only, not tracked in git): the pilot raster source `Single Cell Area Scan 5_26_26/Raman Single Cell Area Scan Huh7.csv` (~117 MB) for a true band image behind Panel A, and a Targeting Setup screenshot showing yellow cell outlines with green `c{id}_p{k}` points for Panel B. Both are optional — the figure is complete as a schematic.

**Prompt for a graphics AI**
Draw a flat, vector, 13.333 × 7.5 in slide on white (`#FFFFFF`), Inter type, no shadows or gradients. Title top-left: "Why we stopped area-scanning: one 11-hour map versus targeted multi-point acquisition"; small grey `EXPERIMENT` and `F11` top-right. Two equal panels (`#F5F7FA` fill, 1 px `#C7CDD6` border), labelled A and B outside their top-left corners. Panel A "PILOT AREA SCAN": a 2.3 in square filled with a fine regular green (`#17A81A`, 35 % opacity) dot lattice, three amber-outlined (`#E8B10A`) pale-grey (`#E9EBEE`) cell blobs on top, a "300 µm" dimension line beneath, and a circular zoom callout labelled "3.66 µm raster pitch" and "Ø 1.3 µm laser spot". Below it, nine thin grey arrows from one cell blob converging into a single green spectrum sparkline, with a crimson (`#C0392B`) badge reading "Only component that assumed 1 spectrum per cell". A six-row hairline table lists 300 × 300 µm, 82 × 82 points, 5 accumulations × 1 s, 6,724 spectra, ~11 h. Panel B "TARGETED MULTI-POINT" repeats the identical square and the same three cells, but carries only five solid green dots inside each cell plus two dashed grey (`#5B6572`) open rings labelled "Blank negative control, ≥ 30 µm". Below, mono text `c{id}_p{k}` and "mean of sub-points · every point retained". Across the bottom, three horizontal bars on an "Acquisition time (h)" axis 0–12: dark grey (`#3A3F45`) ~11 h, a thinner 9.3 h, and a vertically hatched grey ~1 h marked "projected, not measured". Bottom strip: a green rule and the sentence "Eleven hours of raster bought one spectrum per cell across one 300 × 300 µm field; targeted c{id}_p{k} acquisition buys several spectra per cell across a whole coverslip — at a measured 2.56 points per cell." Minimum text size 13 pt.

---

> **REVISION: MERGE→G09** — Headline rho/AUC told three times. G09 is the only version that is an actual plot with both controls on the same axes plus an honesty ledger; F66's caveat strip becomes that ledger, F12's experiment-card framing moves to G01. Must add a sensitivity row showing whether the number uses raw or flat-field-corrected FL, so F99's label instability finally reaches the headline.

### F12 — Experiment 1 — The live/dead virtual-staining baseline everything else is measured against

**Section:** Experiment · **Priority:** core · **Type:** six-panel experiment card (question/design/measurement/analysis/criterion/outcome) with a model-zoo ladder chart at centre

**Why this figure exists**

This is the only completed end-to-end Raman→stain prediction result in the project, so it is the number every later experiment moves against: the per-point-FL experiment exists to raise it, the sensor-placement sweep exists to explain it, and the ML tab exists to re-run it honestly in-app. The question in the audience's head is blunt — *does this actually work, or is it a nice pipeline with no result?* — and the honest answer is "yes, modestly", which only sounds like a result if the leakage discipline and the two controls are visible in the same glance. Without this slide a talk either overclaims (quoting ρ = 0.42 with no controls, so a reviewer assumes size confound or leakage) or underclaims (mentioning "modest" with no baseline, so the audience hears "failed"). It also carries the two caveats the repo's own reviews already confirmed — single batch with random (not grouped) folds, and a winner chosen on the metric it reports — which converts "modest" from a disappointment into a calibrated starting point.

**The one takeaway**

*A label-free Raman spectrum predicts a cell's Live/Dead readout better than cell size and better than chance — but only modestly, on one batch.*

**What it must show**

Verified (source in parentheses; all paths repo-relative):

- Target is a hard constant: `FL_CHANNEL = "Live/Dead"` (`experiments/livedead_ml_experiment.py:61`).
- Unit of prediction = **the cell** — a bag of point spectra plus one FL label (script docstring, line 7).
- Fold constants: `SEED = 1234`, `N_SPLITS = 5`, `N_REPEATS = 3` (`livedead_ml_experiment.py:58-60`). Folds are `StratifiedKFold` on **decile bins of the continuous FL** (`strat_bins(y, 10)`, lines 121-124, 259).
- Leakage discipline, four rules (docstring lines 7-13): per-spectrum preprocessing fit **once** (learns no cross-cell parameter, cannot leak); every cross-cell step — `StandardScaler`, PLS components, the model — fit **inside** each fold; OOF predictions pooled and the metric computed **once** on the full OOF vector; bootstrap CI **over cells** (`boot_ci`, `n_boot=2000`, 2.5/97.5 percentile, lines 138-148).
- Preprocessing chain and its real parameters, from `RamanPreprocessor` defaults (`src/raman/imaging/preprocess.py:90-107`, matching `configs/config.yaml:53-65`): despike Whitaker–Hayes |modified-z| > **7.0**, window **±4** → crop **370–3100 cm⁻¹** → arPLS baseline **λ = 1×10⁶** → Savitzky–Golay **window 9, order 3** → **L2** normalise.
- Feature vector = the cell's **mean** preprocessed spectrum (`build_dataset`, line 106). Binary label = FL > the Explore-tab gate, read from `fl_gates.json["Live/Dead"]["thresholds"][0]` (line 75).
- **Morphology-only control uses cell area in px², not µm²** — `area_by_id[cid] = float(r["area_px"])` (line 88), features `[area, log1p(area)]` into `StandardScaler + Ridge(alpha=1.0)` (lines 154-159). Label the axis `Cell area (px²)`. *(Correction: the research packet said "µm²".)*
- Model zoo actually implemented — **nine** regression approaches, not seven (`reg_approaches`, lines 208-212): `null`, `morphology-only`, `mean→pls`, `mean→ridge`, `mean→rf`, `mean→hgb`, `allpts→pls`, `allpts→rf`, `allpts→hgb`. The docstring's "mil-mean" is realised as the three `allpts→*` arms: a per-point model trained on all training cells' points, predictions mean-pooled per test cell, points kept with their cell so no test point informs training (lines 180-197). Binary zoo is six: `prevalence`, `morphology-only`, `logistic`, `pls-da`, `rf`, `hgb` (lines 214-243).
- Primary framing is the **continuous** FL readout (Spearman ρ) because class balance is **~7 % positive**; binary is secondary and reported with **PR-AUC** as the honest metric under imbalance (docstring lines 15-17; runtime prints prevalence PR-AUC as the floor, line 275).
- Negative control: labels shuffled across cells, re-run through the same OOF harness, "must be ~0" (lines 263-271).
- Headline result: **continuous ρ ≈ 0.42, binary ROC-AUC ≈ 0.69, both beating the morphology-only and permutation controls** (`experiments/README.md:57-59`; restated `docs/superpowers/specs/2026-07-15-ml-tab-design.md:24`).
- Excluded by data limits: within-cell compartment / spatial encoding, because **~2.6 points/cell** means most cells lack both a nuclear and a cytoplasmic point (docstring lines 28-30).
- Caveat 1 — "single-batch, random k-fold (not grouped)" (`ml-tab-design.md:24`), sharpened by the repo's own external review: "All ~2045 cells are one slide; adjacent cells share focus/illumination/drift nuisance that random folds scatter across train/test" → optimistic effect sizes, finding **S4, CONFIRMED** (`docs/planning/EXTERNAL_REVIEW_2026-07-13.md:142`).
- Caveat 2 — selection optimism: nine approaches compared on pooled-OOF ρ, then `best = argmax` over those same OOF predictions, with no outer split, so the quoted ρ is optimistically biased (`docs/planning/REVIEW_FINDINGS.md:173-174`; the `best` selection is at `livedead_ml_experiment.py:263-265`).
- Counterweight worth one line: the same external review calls this harness "above the bar for most academic imaging pipelines" (`EXTERNAL_REVIEW_2026-07-13.md:127-128`).

Flagged / unverifiable — draw as `[PLACEHOLDER — presenter to supply]` in ANNOTATION, `INK-2`:

- **Cell line and passage.** Not derivable from the script. The default session argument is `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip` (line 246) and that data is not in the repo. A same-size session audited later measured **spindly**, bounding-box aspect ratio **median 1.50, p90 2.75**, i.e. explicitly *not* round Huh7 (`RESEARCH_NOTEBOOK.md:1236-1247`). Presenter must state the actual line.
- **n cells, n wavenumbers kept, exact % positive.** Printed at runtime (lines 250-256) but not recorded in the repo.
- **Every per-approach ρ / ROC-AUC / PR-AUC except the two headline numbers**, and every confidence interval.
- **"Dead-cell AUC 0.74" does not appear anywhere in the repo.** The only 0.74 in `RESEARCH_NOTEBOOK.md:4160` is a *different* quantity (per-cell FL agreement rising with sampling: ρ 0.63 all → 0.74 at ≥4 points → 0.92 at ≥5). Do not draw 0.74 on this figure.

**Layout**

13.333 × 7.5 in. Title band 0.45–1.20 in: `Experiment 1 — the live/dead baseline everything else is measured against` at TITLE 28 pt / 600, left margin 0.55 in. `F12` in ANNOTATION mono `INK-2` top-right at y ≈ 0.55; `EXPERIMENT` in ANNOTATION caps `INK-2` right-aligned on the title baseline. Body 1.30–6.55 in.

Three columns, split 3 | 5 | 4 of the 12-column grid with 0.30 in panel gutters: left panel column x = 0.55–3.46 in (2.91 wide), centre x = 3.76–8.61 in (4.85 wide), right x = 8.91–12.78 in (3.87 wide). Every panel is `PANEL` fill with a 1 px `RULE` border, 0.18 in inner padding, no shadow. Panel letters at HEAD 20 pt / 600 `INK`, outside the box, 0.10 in left and 0.02 in up.

Reading path is a Z, stated for the designer: down the left column (A→B→C), into the centre chart (D), then up the right column (E→F).

- **Left column**, three stacked panels, 0.26 in vertical gutter, each 1.58 in tall: **A QUESTION** 1.30–2.88, **B DESIGN** 3.14–4.72, **C MEASUREMENT** 4.98–6.55. Each is a HEAD-size ALL-CAPS panel head plus 3–4 LABEL-size lines. ~22 % of canvas.
- **Centre, D OUTCOME**, one panel 1.30–6.55 in (full body height), the largest object on the slide (~37 %). It contains the model-zoo ladder.
  - **Chart:** horizontal lollipop ladder, six rungs, plot area x = 4.20–7.60 in, y = 2.55–5.60 in. Row pitch 0.50 in.
  - **X axis** (bottom only; no top/right spine, no box, no gridlines): `Spearman ρ, pooled out-of-fold (unitless)`, range **−0.10 to 0.60**, ticks at **−0.1, 0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6**, ANNOTATION 13 pt. A 1 px `RULE` vertical line at **ρ = 0** running the plot height, its tick explicitly labelled `0`.
  - **Y rows, top → bottom** (this exact order; each row is a hairline `RULE` rail from x = 0 to its marker, with a marker at the value, direct-labelled at LABEL 16 pt to the LEFT of the axis at x = 3.94–4.18 in):
    1. `All points → mean-pooled` · sub-label ANNOTATION `allpts→pls / rf / hgb`
    2. `Mean spectrum → trees` · `mean→rf / mean→hgb`
    3. `Mean spectrum → linear` · `mean→pls / mean→ridge`
    4. `Cell area only` · `morphology-only — "is the Raman even needed?"`
    5. `Null (train mean)`
    6. `Permuted labels` · `negative control — must collapse to ~0`
  - Rows 1–3 carry **filled** markers, rows 4–5 **open rings**, row 6 an open ring with a **dashed** outline. Only the single best Raman rung carries a printed value, `ρ = 0.42`, in LABEL 500 immediately right of its marker. All other marker positions are unrecorded: draw them as open rings sitting on a 1 px `RULE` dashed rail with one shared note beneath the axis — `Per-approach values: [PLACEHOLDER — presenter to supply]` in ANNOTATION `INK-2`.
  - **Two headline callouts**, stacked top-right inside panel D at x = 6.55–8.43, y = 1.55–2.35 in, each a number at HEAD 20 pt / 600 above an ANNOTATION caption:
    `ρ = 0.42` / `Continuous FL readout — PRIMARY` and `ROC-AUC = 0.69` / `Binary, FL > gate — SECONDARY (~7 % positive; PR-AUC is the honest one)`.
  - Footer inside panel D, ANNOTATION `INK-2`, one line at y ≈ 6.20: `Grouped for legibility — 9 regression approaches ran; full table in notes.`
- **Right column**: **E ANALYSIS** 1.30–3.90 in (2.60 tall) and **F CRITERION & VERDICT** 4.16–5.93 in (1.77 tall). F stops at 5.93 to clear the locator inset. ~24 % of canvas.
- **LOCATOR INSET**, bottom-right, 2.60 × 0.52 in, right edge on the right margin (x = 10.18–12.78), bottom edge at y = 6.55. Standard 18-segment rail; the active run is the final **MODEL** phase group, filled `SOFTWARE` `#46618C` with a 1 px `INK` outline, everything else `NEUTRAL-1` `#DDE1E7`. Caption in ANNOTATION: `[PLACEHOLDER — presenter to supply] · MODEL` (the stage number comes from the F19 master rail, which is not in the repo).
- **TAKEAWAY strip**, full width from y = 6.65 in, height 0.45 in: a 3 px left rule in `RAMAN-532` `#17A81A`, then the sentence at HEAD 20 pt / 600 `INK`.

**Color & style application**

- `RAMAN-532` `#17A81A` — the three Raman-model rungs (filled 0.13 in disks) and the takeaway strip's left rule. Licensed under §2.2: these bars measure the quality of something *predicted from* Raman. This is the only saturated hue on the slide, so the eye lands on the result.
- `NEUTRAL-4` `#6B7480` — the `Cell area only` and `Null (train mean)` rungs: **open rings, 1.5 px stroke, no fill**. Fill state (open vs filled) is the redundant encoding, so the ladder survives deuteranopia and greyscale without relying on the green/grey lightness gap.
- `BLANK` (no fill, `#5B6572` **dashed** 1.5 px outline, dash `4,3`) — the `Permuted labels` rung. Reuses the deck's negative-control motif exactly: emptiness *is* the encoding, and a negative control is what BLANK means.
- `FIX` `#0F766E` — the four leakage rules in panel E, each preceded by a 0.26 in filled `FIX` rounded chip with a white `✓`. These are guards that close a failure mode, which is precisely the FIX badge's meaning. No teal appears as an area fill anywhere else, so there is no `NUCLEUS` collision.
- `PROBLEM` `#C0392B` — used only in **OPEN** badge form in panel F: `PANEL` fill with a 1.5 px `#C0392B` outline and a `!`, per §6.9. Never a filled shape, never a data mark, so it can never be confused with the green rungs.
- `INK` `#1F2937` type, `INK-2` `#5B6572` for units, sub-labels, footnotes and every `[PLACEHOLDER — presenter to supply]`. `RULE` `#C7CDD6` for panel borders, lollipop rails and the ρ = 0 line. `PANEL` `#F5F7FA` panel fill on `PAPER` `#FFFFFF`.
- `SOFTWARE` `#46618C` — locator inset active segments only.
- Motifs reused: **fix badge** (§6.9) in E, **problem/OPEN badge** (§6.9) in F, **locator inset** (§5). No cell glyph, no laser spot, no spectrum sparkline — this figure is about a number, not an image.
- Type: Inter throughout; JetBrains Mono at the same pt size for the literal machine strings `FL_CHANNEL = "Live/Dead"`, `livedead_ml_experiment.py`, `mean→hgb`, `allpts→rf`, `fl_gates.json`, `SEED = 1234`.

**Annotations & callouts**

Panel heads (HEAD, ALL-CAPS, +40/1000 tracking): `A · QUESTION` · `B · DESIGN` · `C · MEASUREMENT` · `D · OUTCOME` · `E · ANALYSIS` · `F · CRITERION & VERDICT`

A — QUESTION
- `Can a label-free Raman spectrum predict a cell's Live/Dead fluorescence readout?`
- `And is the Raman even needed — or would cell size do?`
- ANNOTATION mono: `FL_CHANNEL = "Live/Dead"` — a hard constant, not a runtime choice.

B — DESIGN
- `Unit of prediction = the CELL: a bag of point spectra + one FL label.`
- `One saved session (.zip). n cells = [PLACEHOLDER — presenter to supply]`
- `~2.6 points per cell — too thin for within-cell compartment encoding, which is excluded.`
- `Cell line: [PLACEHOLDER — presenter to supply]` · ANNOTATION: `a same-size session audited later was spindly (aspect median 1.50, p90 2.75), not round Huh7`

C — MEASUREMENT
- `WITec confocal Raman, 532 nm.`
- `Despike |z| > 7.0 (±4) → crop 370–3100 cm⁻¹ → arPLS λ = 1×10⁶ → SG (9, 3) → L2`
- `Feature = the cell's mean preprocessed spectrum.`
- `Binary label = FL > the Explore gate threshold.`

D — OUTCOME (chart)
- Axis title: `Spearman ρ, pooled out-of-fold (unitless)`
- Callouts: `ρ = 0.42` / `Continuous FL readout — PRIMARY` ; `ROC-AUC = 0.69` / `Binary, FL > gate — SECONDARY (~7 % positive; PR-AUC is the honest one)`
- Under-axis note: `Per-approach values: [PLACEHOLDER — presenter to supply]`
- Footer: `Grouped for legibility — 9 regression approaches ran; full table in notes.`

E — ANALYSIS (each line preceded by a `✓` FIX chip)
- `Preprocessing fit ONCE — it learns no cross-cell parameter, so it cannot leak.`
- `Every cross-cell step — scaler, PLS components, model — fit INSIDE each fold.`
- `Out-of-fold predictions pooled; metric computed once on the full OOF vector.`
- `Bootstrap CI resampled over cells (2,000 resamples).`
- ANNOTATION mono foot: `SEED = 1234 · 5 folds × 3 repeats · stratified on FL deciles`

F — CRITERION & VERDICT
- `Pre-registered: beat the null AND beat cell-area-only; permuted labels must collapse to chance.`
- Verdict chip, `FIX` fill, white text, ANNOTATION caps: `✓ BOTH MET — REAL BUT MODEST`
- Three OPEN badges, LABEL weight, `PROBLEM` text:
  `OPEN  Single batch, one slide — folds are random, not grouped`
  `OPEN  Winner chosen on the metric it reports`
  `OPEN  ~7 % positive — read PR-AUC, not ROC-AUC`

TAKEAWAY strip
- `A label-free Raman spectrum predicts a cell's Live/Dead readout better than cell size and better than chance — but only modestly, on one batch.`

**Deliberately omitted**

- ROC and PR curves — they answer a second question (operating point), and this figure carries one takeaway.
- The full nine-row model table — grouped to six rungs so the ladder reads in 20 s; the table belongs in speaker notes.
- A preprocessing before/after spectrum plot — the chain's parameters are the load-bearing part here; the visual belongs to the Methods section.
- A cross-validation fold cartoon — four one-line rules read faster than a fold diagram and are what a reviewer actually probes.
- Any micrograph, cell glyph or laser-spot motif — the unit of this figure is a number, not a picture.
- The string "dead-cell AUC 0.74" — it does not exist anywhere in the repo, and the only 0.74 there is an unrelated FL-agreement value.

**Data / assets needed**

- **The console output of** `python experiments/livedead_ml_experiment.py <session.zip>` — its two printed tables (`=== CONTINUOUS FL readout regression (primary) ===` and `=== BINARY FL>gate (secondary) ===`) are literally the chart's data: per-approach Spearman ρ with bootstrap CI, Pearson r, R², ROC-AUC and PR-AUC, plus the header lines giving n cells, wavenumbers kept and % positive.
- **Blocker the presenter must clear first:** as committed the script does `sys.path.insert(0, <repo>/src)` then `import preprocess` (`experiments/livedead_ml_experiment.py:45-46`), but `src/preprocess.py` does not exist after the package migration — the module is now `src/raman/imaging/preprocess.py`. `docs/superpowers/specs/2026-07-15-ml-tab-design.md:24` records the same ("currently broken, a stale `import preprocess`"). Either fix the import or supply the previously recorded output.
- **The session file**, which is not in the repo (code-only backup). Script default: `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip`.
- **Cell line, passage and batch date** — must come from the presenter's lab record.
- **The stage number for the locator inset**, from the F19 master workflow rail.
- No micrographs, no screenshots, no rendered app output.

**Prompt for a graphics AI**

Draw a flat, vector, 13.333 × 7.5 in light-background (#FFFFFF) scientific slide in Inter. Top-left title at 28 pt: "Experiment 1 — the live/dead baseline everything else is measured against"; right-aligned tag "EXPERIMENT" and "F12" in #5B6572. Body is three panels (#F5F7FA fill, 1 px #C7CDD6 border, no shadows): a narrow left column split into three stacked boxes headed "A · QUESTION", "B · DESIGN", "C · MEASUREMENT"; a wide centre box "D · OUTCOME"; a right column split into "E · ANALYSIS" and "F · CRITERION & VERDICT". Centre panel holds a horizontal lollipop chart, six rows top-to-bottom labelled "All points → mean-pooled", "Mean spectrum → trees", "Mean spectrum → linear", "Cell area only", "Null (train mean)", "Permuted labels". X axis only (no gridlines, no top/right spines): "Spearman ρ, pooled out-of-fold (unitless)", −0.10 to 0.60, ticks every 0.10, a thin vertical line at 0. Top three rows use filled #17A81A green disks; rows 4–5 open #6B7480 rings; row 6 an open dashed #5B6572 ring. Print "ρ = 0.42" beside the top row only; elsewhere "[PLACEHOLDER — presenter to supply]" in 13 pt #5B6572. Add two 20 pt callouts "ρ = 0.42" and "ROC-AUC = 0.69". Panel E lists four ticked #0F766E chips; panel F shows a teal "✓ BOTH MET — REAL BUT MODEST" chip and three outlined #C0392B "OPEN" badges. Bottom strip: 3 px #17A81A rule plus "A label-free Raman spectrum predicts a cell's Live/Dead readout better than cell size and better than chance — but only modestly, on one batch." Nothing below 13 pt; no icons, gradients or 3D.

---

### F13 — Experiment 2 — The bottleneck was the label: per-point footprint FL beats the whole-cell mean

**Section:** Experiment · **Priority:** core · **Type:** experiment card whose design panel is the 2×3 label grid converging on one fixed target, with a paired-Δ forest plot as the outcome

**Why this figure exists**

The audience has just been told the platform's live/dead baseline is *modest* (continuous ρ ≈ 0.42). The question forming in every head is "so is Raman just weak?" This figure answers it: a large slice of that ceiling was **label noise we put there ourselves** — every Raman point inside a cell inherited one whole-cell-mean fluorescence value (`regionprops(...).intensity_mean`, `src/raman/imaging/cells.py:248`), so a spatially heterogeneous stain was flattened before the model ever saw it. Without this slide the talk has a completed hypothesis test with a decisive result and no way to show *why the comparison is trustworthy* — and the trust is the interesting part: a four-lens adversarial review forced the training label to be decoupled from the evaluation target, because scoring each labelling scheme against *its own* target compares correlations against different y-vectors, so a higher ρ could merely mean one target is intrinsically easier to predict. The slide therefore has to show the design fix and the result in one breath, plus the scope limit, or the first question from the floor ("didn't local just get an easier target?") kills it.

**The one takeaway**

*The label, not the model, was the bottleneck — fluorescence measured over each point's own laser-spot footprint beats the broadcast whole-cell mean (within-cell Δρ +0.311), while beam-profile weighting adds nothing.*

**What it must show**

All values verified in `RESEARCH_NOTEBOOK.md` lines 4085–4171 (entry "2026-07-14 — Per-point fluorescence co-localization"), the pre-registered spec `docs/superpowers/specs/2026-07-14-per-point-fl-colocalization-design.md`, and `experiments/pointfl_colocalization_experiment.py`.

- **The 2×3 training-label grid**, exactly as pre-registered (spec §4.2 table, lines 116–119): rows = FL source `raw` / `flat-field corrected`; columns = locality `global (whole-cell mean)` / `local flat disk` / `local Airy-weighted`. Cell letters are the spec's own: **A B C** (raw row) and **A′ B′ C′** (corrected row). Literal machine scheme strings, verified at `pointfl_colocalization_experiment.py:128–129`: `global_raw`, `local_flat_raw`, `local_weighted_raw`, `global_corr`, `local_flat_corr`, `local_weighted_corr`.
- **One fixed evaluation target**, `T_local` — the local flat-disk footprint FL per point, the **primary** yardstick (spec §4.5, lines 186–189). `T_cell` (whole-cell mean) is confirmatory. All six labels are scored against the same held-out target on the same folds, so only the label varies.
- **The struck-out naive design**, in words: "each scheme scored against its *own* target" → forbidden, because those are different y-vectors (spec §4.5 lines 175–180).
- **Paired Δ forest plot**, x = Δ Spearman ρ (local − global), unitless. Verified rows:
  - Overall, at fixed `T_local`: **+0.216 [+0.195, +0.238]** (NB:4135–4136)
  - **Within-cell: +0.311 [+0.287, +0.336]** (NB:4137–4138) — the decisive row
  - Within-cell, ≥ 4 points/cell (504 cells): **+0.253 [+0.220, +0.290]** (NB:4156)
  - Within-cell, exactly 5 points/cell (212 cells, count constant): **+0.267 [+0.210, +0.323]** (NB:4157–4158)
  - Within-cell, independent 600-cell subsample: **+0.438 [+0.365, +0.500]** (NB:4146)
  - Beam weighting, Δ(Airy − flat): **Δ ≈ 0, "no measurable effect"** (NB:4138–4139). The notebook records no interval for this arm → its CI is drawn as `[PLACEHOLDER — presenter to supply]`.
- **Both controls**, as chips: negative (permuted labels) collapses to **ρ ≈ 0.04 / −0.03**; synthetic positive/sensitivity control **passes** — a within-cell effect injected from a real CH-stretch Raman band, 2850–2960 cm⁻¹ (`pointfl_colocalization_experiment.py:834`), is recovered by the local model and not by the global one, so a null would have been a real null, not underpowered.
- **The pre-registered productionization trigger was met** (spec §9, lines 367–374): persist per-point footprint FL and make it the ML target.
- **The scope limit, on the slide**: the gain is point-level/subcellular. It does **not** improve cell-level dead-cell detection, because "dead" is defined as top-k % of the whole-cell mean (NB:4140–4141; spec §5.2).
- **Provenance strip**: n = 2044 cells · 5239 measured points · 2.56 points/cell · **single batch** · session `Save_Session_21_Date_7_7_26.zip` · 5-fold × 3 repeats CV **grouped by cell**, seed 1234, bootstrap CI resampling cells (n = 1000) (`pointfl_colocalization_experiment.py:114–116, 914`).
- **Laser-spot footprint**, if the icon carries a dimension: Ø = 1.22·λ/NA = **1.18 µm** at λ 532 nm and **NA 0.55 (assumed — NOT persisted in the session**, flagged at `pointfl_colocalization_experiment.py:123`); = 1.6 px radius, ≈ 3.25 px across at 0.363 µm/px (NB:4110–4112). Deck default "Ø 1.3 µm" assumes NA 0.5 — use the session's real value here.

**Layout**

Canvas 13.333 × 7.5 in. Title band, body 1.30–6.55 in, takeaway strip from 6.65 in. Two panels, 7 + 5 columns.

**Panel A — DESIGN** (x 0.55–7.61 in, y 1.55–5.40 in; ~55 % of body width). Letter `A` outside at top-left (x 0.45, y 1.53).
1. Panel head at top: `Design — six training labels, one fixed yardstick`.
2. **Locality icon row** (y 2.00–2.55): three 0.42 in cell glyphs, one per grid column, doubling as the column headers. Left glyph: three green laser-spot disks inside one cell, each tagged with an **identical** blue FL swatch (the broadcast mean). Middle: the same three spots, each tagged with a **different** blue swatch (footprint value). Right: same as middle, but each disk drawn as three concentric step-rings (bright centre → dim rim) to denote the Airy weight. One `not to scale` annotation under the row.
3. **2×3 grid** (y 2.65–3.85): row-label column 1.30 in (`raw`, `flat-field corrected`), three 1.55 in condition columns. Each cell holds its letter (A/B/C/A′/B′/C′) at LABEL size, centred. Cells **B** and **A** (raw row) carry a 1.5 px purple outline — they are the compared pair.
4. **The fork** (y 3.95–4.95): a bracket gathers all six cells into one stem. Right arm = solid causality arrow to the **fixed-target box** (x 3.60–7.40, y 4.30–4.90): `Fixed evaluation target — T_local` / `flat-disk footprint FL at each point (primary)`. Left arm = dashed crimson arrow with a ✕ at its midpoint to a ghost box (x 0.75–3.20, same y): `naive: each scheme scored against its own target`.
5. **Scope-limit strip** at panel bottom (y 5.55–5.95, full panel width), 3 px `NEUTRAL-3` left rule.
6. **Provenance line** (ANNOTATION, x 0.55–10.00, y 6.15) — must stop clear of the locator inset.

**Panel B — OUTCOME** (x 7.83–12.78 in, y 1.55–5.80 in; ~40 % of body width). Letter `B` outside at (7.73, 1.53).
1. Panel head: `Outcome — paired Δ Spearman ρ (local − global)`.
2. **Forest plot**, six rows at 0.46 in pitch (y 1.95–4.71). Each row: label left + value & CI right-aligned on the *same* line (ANNOTATION), CI bar and marker on the line below. Two group tags in `INK-2` caps at the left: `AT FIXED T_local` (row 1) and `WITHIN-CELL COMPONENT` (rows 2–5); row 6 sits under `NULL ARM`.
3. **X-axis** at y 4.71–5.06: `Δ Spearman ρ, local − global (unitless)`, range **−0.10 to +0.55**, ticks at −0.1, 0, +0.1, +0.2, +0.3, +0.4, +0.5. **No gridlines**; one 1.5 px `INK-2` vertical rule at zero running the full plot height. Zero sits at ≈ 15 % from the left of the plot area.
4. **Control chips** (y 5.16–5.55), two stacked ANNOTATION lines with small check marks.
5. **Trigger chip** (y 5.62–5.88): filled teal chip, white ✓, `TRIGGER MET`.
6. **Locator inset** bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y 6.55.

Reading order: grid → fork → target box → forest plot → controls → trigger → takeaway.

**Color & style application**

- `FL1` `#2E74D9` (dark `#5B9BF5`) — every fluorescence *value*: the swatches on the laser spots, the target-box accent. This is the Fixable Blue live/dead channel (`FL_CHANNEL = "Live/Dead"`), so blue is the honest emission colour. Tint varies **only** where it encodes a different measured FL value.
- `RAMAN-532` `#17A81A` (dark `#3FD13F`) — the three laser-spot disks in each icon (motif §6.3, filled = acquired), with the 1 px `PAPER` halo ring.
- `CELL-EDGE` `#E8B10A` — 2 px cell outlines in the icons, outline only. `BF` fill `#E9EBEE` / stroke `#8C9196` — the cell interior. Cell glyph = Huh7 shape, aspect ≈ 1.1 (motif §6.1).
- `SIG` `#6A3D9A` (dark `#A87CD6`) — filled circle marker + 2 px solid CI bar for all five rows whose CI excludes zero; also the 1.5 px outline on the two compared grid cells; also the 3 px left rule on the TAKEAWAY strip (the figure's dominant semantic colour).
- `NS` `#BFC6CF` with 1 px `NEUTRAL-3` stroke — **open ring**, no fill, for the Airy-vs-flat weighting row.
- `PROBLEM` `#C0392B` (dark `#E8695B`) — the dashed struck-out naive-design arrow, its ✕, and the ghost box's dotted outline + reason text. Nothing else.
- `FIX` `#0F766E` (dark `#31A79D`) — the `TRIGGER MET` chip only (fix-badge geometry, §6.9, closest rule; word swapped for the pre-registered decision).
- `PANEL` `#F5F7FA` fills, `RULE` `#C7CDD6` hairlines and grid rules, `INK` `#1F2937` type/axes/causality arrow, `INK-2` `#5B6572` annotation, units, group tags, zero rule. `NEUTRAL-3` `#98A1AC` — the scope-strip rule.
- Motifs reused: cell glyph (§6.1), laser-spot glyph (§6.3), dataflow vs causality arrows and the struck-out path (§6.7), fix badge (§6.9), locator inset (§5).
- Redundant encoding: significant = filled marker **and** purple **and** the printed CI; null = open ring **and** grey **and** the words "no measurable effect". Greyscale-safe.

**Annotations & callouts**

- Title: `Experiment 2 — The bottleneck was the label: per-point footprint FL beats the whole-cell mean`
- Section tag (right, ANNOTATION caps): `EXPERIMENT` · Figure ID: `F13`
- Panel A head: `Design — six training labels, one fixed yardstick`
- Locality column heads: `Global — whole-cell mean` · `Local — flat disk` · `Local — Airy-weighted`
- Under icon row: `not to scale · laser spot Ø 1.22·λ/NA = 1.18 µm (λ 532 nm, NA 0.55 assumed — not stored in session)`
- Row labels: `raw` · `flat-field corrected`
- Grid footnote (mono): `paired Δ compares local_flat_raw − global_raw`
- Bracket label: `all six scored against ONE target — only the label varies`
- Target box: `Fixed evaluation target — T_local` / `flat-disk footprint FL at each point (primary yardstick)`
- Reject arm: `✕ naive: each scheme scored against its own target` / `different y-vectors — a higher ρ could just mean an easier target`
- Panel B head: `Outcome — paired Δ Spearman ρ (local − global)`
- Forest rows (label · value):
  `Overall, at fixed T_local` · `+0.216 [+0.195, +0.238]`
  `Within-cell` · `+0.311 [+0.287, +0.336]`
  `Within-cell, ≥ 4 points/cell (504 cells)` · `+0.253 [+0.220, +0.290]`
  `Within-cell, exactly 5 points/cell (212 cells)` · `+0.267 [+0.210, +0.323]`
  `Within-cell, 600-cell subsample` · `+0.438 [+0.365, +0.500]`
  `Beam weighting: Airy − flat` · `Δ ≈ 0 — no measurable effect · CI [PLACEHOLDER — presenter to supply]`
- Axis title: `Δ Spearman ρ, local − global (unitless)`
- Control chips: `✓ Negative control — permuted labels collapse to ρ ≈ 0.04 / −0.03` and `✓ Positive control — injected within-cell effect (CH-stretch 2850–2960 cm⁻¹) recovered by local, not by global`
- Trigger chip: `✓ TRIGGER MET` + `pre-registered (spec §9): persist per-point FL, make it the ML target`
- Scope strip: `Scope: the gain is subcellular. Cell-level dead detection is unchanged (local ≈ global) — "dead" is defined on the cell mean.`
- Provenance line: `n = 2044 cells · 5239 measured points · 2.56 points/cell · single batch · 5-fold × 3 repeats CV grouped by cell, seed 1234 · bootstrap CI over cells`
- Locator caption: `[PLACEHOLDER — presenter to supply stage numbers] · RE-JOIN–MODEL`
- Takeaway strip: `The label, not the model, was the bottleneck: per-point footprint FL beats the whole-cell mean by Δρ +0.311 within-cell — beam-profile weighting adds nothing.`

**Deliberately omitted**

- The `T_cell` confirmatory yardstick and the raw-vs-corrected result rows — the row axis of the grid barely moves the within-cell contrast (flat-field is ~constant across one cell), so showing it twice buys nothing.
- The dead-detection metric block (R-precision, enrichment, PR-AUC at k ∈ {5 %, 10 %}) — the scope strip states the null in one clause; the metrics belong to F-cell-level.
- The full preprocessing chain (crop [370, 3100] cm⁻¹ → despike → arPLS 1e6 → SG(9,3) → L2) — speaker notes; only the L2 consequence matters and it does not need pixels here.
- The between-cell vs within-cell decomposition arithmetic — the forest plot already separates the two components by row.
- The estimator zoo (null / ridge α=10 / PLS n=15 / RF) — the claim is a paired Δ under one fixed pipeline; naming three models invites a model conversation this slide is explicitly not about.

**Data / assets needed**

Fully vector/schematic — **no micrograph, screenshot, or exported plot required**. Every number is already in `RESEARCH_NOTEBOOK.md:4085–4171`. The presenter must supply three things: (1) the **CI for the Airy-vs-flat weighting arm**, which the notebook records only as "Δ ≈ 0" — it is printed by `paired_delta_point` in the experiment's stdout (`experiments/pointfl_colocalization_experiment.py:697–701`) and needs a re-run or the saved log; (2) the **S1–S18 stage numbers** for the locator inset caption (phase span is RE-JOIN–MODEL); (3) confirmation of the **deck experiment number** — this deck slot says "Experiment 2" but the source card is titled "Experiment 3", so the ordinal must be reconciled against F11/F12 before printing. Re-running the experiment needs the session `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip` (1.6 GB, under `data/`, local-only — the repo tracks code, not data): `PYTHONPATH=src python experiments/pointfl_colocalization_experiment.py`.

**Prompt for a graphics AI**

Draw a flat, two-panel 13.333 × 7.5 in scientific slide on white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left: "Experiment 2 — The bottleneck was the label: per-point footprint FL beats the whole-cell mean"; "EXPERIMENT" and "F13" top-right in grey `#5B6572`. LEFT panel (55 % width), headed "Design — six training labels, one fixed yardstick": three small cell icons as column headers — amber `#E8B10A` outlines, pale `#E9EBEE` fill, three green `#17A81A` laser dots inside each; in icon 1 all three dots carry the same blue `#2E74D9` swatch, in icons 2 and 3 each dot carries a different blue swatch. Beneath, a 2×3 table, rows "raw" / "flat-field corrected", columns "Global — whole-cell mean" / "Local — flat disk" / "Local — Airy-weighted", cells lettered A B C and A′ B′ C′; outline cells A and B in purple `#6A3D9A`. A bracket gathers all six into one stem that forks: a solid dark `#1F2937` arrow right into a box "Fixed evaluation target — T_local", and a dashed crimson `#C0392B` arrow left with a ✕ into a dotted ghost box "naive: each scheme scored against its own target". RIGHT panel: a six-row forest plot, x-axis "Δ Spearman ρ, local − global (unitless)" from −0.10 to +0.55, a grey vertical zero rule, no gridlines; five rows as filled purple `#6A3D9A` circles with solid CI bars at +0.216 [+0.195,+0.238], +0.311 [+0.287,+0.336], +0.253 [+0.220,+0.290], +0.267 [+0.210,+0.323], +0.438 [+0.365,+0.500]; one row as a hollow grey `#BFC6CF` ring at 0 labelled "Δ ≈ 0 — no measurable effect". Below it a teal `#0F766E` chip "✓ TRIGGER MET". Bottom strip: a 3 px purple rule and the sentence "The label, not the model, was the bottleneck".

---

> **REVISION: MERGE→F99** — Same measurement, opposite spin: Spearman 0.96 two-model agreement, and the gradient removed is largely sample tilt. One canvas, kept in the protected Problems section.

### F14 — Experiment 3 — Validating the fluorescence flat-field correction, and finding a sample tilt

**Section:** Experiment · **Priority:** supporting · **Type:** experiment card with the fitted focal-tilt plane as the measurement panel and two agreement scatters as the outcome

**Why this figure exists**

Fluorescence is the ML target, and the per-cell fluorescence value the app ships is not the raw outline mean — it is the flat-field-*corrected* mean (stored vs corrected ρ = 1.000, `RESEARCH_NOTEBOOK.md` 2026-07-14). On session 21 that correction is large: it rescales cells by ±30–50 % depending on where they sit, drops the raw-vs-corrected per-cell agreement to ρ ≈ 0.44, and changes about two thirds of the top-k "dead" set. So a preprocessing default silently decides which cells are labelled dead. Without this slide, the first question from the floor — "why do you trust that correction?" — has no answer, and the second finding (that the gradient being removed is mostly sample tilt, not vignetting) never reaches the methods section, where it must be disclosed.

**The one takeaway**

*Two independent illumination models agree on the per-cell correction (Spearman 0.96) and it halves background non-uniformity — but the gradient it removes is largely a sample tilt, so the correction is not purely optical.*

**What it must show**

- The fitted focal-Z plane across the fluorescence mosaic, from the **40 session landmarks'** measured focal Z: **R² = 1.00**, tilt **6.67 µm per 1000 px**, almost entirely along X, spanning **0–80 µm** high-to-low; the high side is the left of the field. Source: `data/targeting/flatfield_sanity/FIGURES.md` §Fig 2 + `make_figures.py`; raster `fig2_illumination_vs_focalZ_S21.png` panel (a).
- Mosaic frame: **14,375 px (X) × 13,294 px (Y)**, `um_per_px = 0.363`. Source: `FIGURES.md` line 3–4; `RESEARCH_NOTEBOOK.md:4130`.
- Agreement scatter 1 — per-cell flat-field divisor under the app's **"local" smoothed-background** model vs an independent **2-D order-2 polynomial** model: **Spearman 0.96 / Pearson 0.93**. Local-model divisor 5–95 % = **0.71–1.52**. Source: `ff_sanity_numbers.py:31–33`; `FIGURES.md` §Fig 1. Polynomial-model 5–95 % range = "[PLACEHOLDER — presenter to supply]" (printed by the script, not recorded in the repo).
- Agreement scatter 2 — normalised illumination field at each landmark vs that landmark's measured focal Z: **Spearman 0.81 / Pearson 0.92**, n = 40, monotone above ≈15 µm. Source: `make_figures.py` + `fig2_...png` panel (c).
- Verification chip 1: correction **halves background non-uniformity, CV 0.51 → 0.26** (`ff_sanity_numbers.py:55`).
- Verification chip 2: **not cell contamination** — corr(illumination field, local cell density) = **−0.10** (`ff_sanity_numbers.py:43`).
- Disclosure chip (open, not closed): the correction therefore **also absorbs a focal-tilt term** — a reasonable cross-cell normalisation, but "not purely optical" in methods (`RESEARCH_NOTEBOOK.md:4069–4070`).
- Decision line: **corrected FL by default; raw always preserved and the correction recorded** (`RESEARCH_NOTEBOOK.md:4072–4077`; implemented in `fl_channels.compute_readouts_dual`).
- Provenance line naming the session and the method change: session 21 (`Save_Session_21_Date_7_7_26.zip`, "Live&Dead" channel; the same session audited at 2,044 cells / 5,239 measured points), and — verified, worth one clause — the app's default method **flipped to "Smooth Polynomial" on 2026-07-17**, with "Local Patchy" now warning before use (`RESEARCH_NOTEBOOK.md:2587–2592`). The two models that agree here are exactly those two options.

**Layout**

BODY is a **3 + 9 column split**. Reading order: text spine top-to-bottom, then A → B → C, then the strip.

*Left text spine (3 cols, ≈2.68 in, no panel box, no letter).* Three stacked card fields, each a HEAD-caps kicker in `INK-2` over 2 lines of LABEL text in `INK`, separated by 1 px `RULE` hairlines:
1. `QUESTION` — the correction rescales cells ±30–50 %; is it real?
2. `DESIGN` — one FL mosaic, two independent illumination models, 40 landmark focal-Z values.
3. `DECISION` — corrected FL by default, raw preserved.

*Right 9 cols, upper row (≈3.2 in tall): three equal panels, 3 cols each.*

- **A — Measurement: fitted focal-Z plane.** Raster of the plane over the mosaic, **cividis** ramp, image convention (y increases downward). x = `Mosaic X (px)`, 0 → 14,375, ticks 0 / 7,000 / 14,000. y = `Mosaic Y (px)`, 0 → 13,294, ticks 0 / 6,000 / 12,000. The 40 landmarks overplotted as 0.06 in circles filled from the same ramp with a 1 px `PAPER` stroke. Horizontal dimension line across the panel bottom with arrowheads, labelled with the tilt. Colourbar right, `Focal Z (µm)`, ticks 0 / 40 / 80.
- **B — Outcome 1: two illumination models agree.** Square scatter, one dot per segmented cell. x = `Flat-field divisor, local smoothed-background model (unitless)`; y = `Flat-field divisor, 2-D order-2 polynomial model (unitless)`. Both axes 0.6 → 1.7, ticks 0.6 / 1.0 / 1.4. Dashed `y = x` identity line corner to corner. A short bracket under the x axis spanning 0.71–1.52 labelled `local model, 5–95 %`. A tick label callout at 1.0: `1.0 = no change`.
- **C — Outcome 2: brightness tracks focal height.** Square scatter, 40 dots. x = `Landmark focal Z (µm)`, 0 → 85, ticks 0 / 20 / 40 / 60 / 80. y = `Normalised illumination field at landmark (unitless, mean = 1)`, 0.5 → 2.1, ticks 0.5 / 1.0 / 1.5 / 2.0. Real shape: a low cluster at 0–15 µm around 0.6–0.9, then a monotone rise to ≈1.3–2.0 by 75–80 µm.

*Right 9 cols, lower strip (≈1.0 in): three chips in a row*, left to right — two FIX chips (CV, density) and one OPEN disclosure badge. Bottom-right of the canvas: the locator inset (2.60 × 0.52 in). TAKEAWAY strip full width at y = 6.65 in.

Axis spines: left and bottom only. No gridlines in B or C. Panels A/B/C carry the `PANEL` fill with a 1 px `RULE` border; the text spine does not.

**Color & style application**

- `FL1` `#2E74D9` — the 40 dots in panel C, its y-axis title, and the 3 px left rule of the TAKEAWAY strip. This figure is about the live/dead fluorescence channel, so blue is the correct reserved hue.
- Panel A ramp: **cividis** (permitted sequential), matching the source figure; colourbar mandatory with `Focal Z (µm)` and its 0 / 40 / 80 ticks. The landmark circles use the same ramp so mark and surface are one encoding.
- Panel B dots: `NEUTRAL-3` `#98A1AC` filled disks — a non-semantic model-vs-model comparison; identity line 1.5 px dashed `INK-2` `#5B6572` (dash `4,3`).
- `FIX` `#0F766E` — the two validation chips only, each a filled rounded chip with a white `✓` (motif 9).
- `PROBLEM` `#C0392B` — the disclosure badge only, drawn in the OPEN style: `PANEL` fill, 1.5 px `PROBLEM` outline, `!` glyph. It indicts nothing in the data; it flags an undisclosed methods item.
- Type: `INK` `#1F2937` for titles/labels, `INK-2` `#5B6572` for units, ticks, kickers and the provenance line. Machine strings (`fl_channels.py`, `estimate_flatfield`, the session filename) in **JetBrains Mono** at ANNOTATION size.
- Motifs reused: the FIX badge, the OPEN problem badge, the locator inset, dimension line with a real unit. No cell glyph, no laser spot, no swimlane.
- Redundant encoding: B and C are separated by marker colour **and** by panel position and axis units; the chips are separated by fill state **and** by their `✓` / `!` glyphs.

**Annotations & callouts**

- Title: `Experiment 3 — Validating the fluorescence flat-field correction, and finding a sample tilt`
- Section tag: `EXPERIMENT` · Figure ID: `F14`
- Spine: `QUESTION` / "The shipped per-cell FL is flat-field-corrected. It rescales cells ±30–50 %, drops raw-vs-corrected agreement to ρ ≈ 0.44, and changes ~⅔ of the top-k 'dead' set." · `DESIGN` / "One FL mosaic (session 21). Two independent illumination models; 40 landmark focal-Z values." · `DECISION` / "Corrected FL by default. Raw always preserved, correction recorded."
- A heading: `A  Measurement — fitted focal-Z plane (n = 40 landmarks)`
- A in-panel: `Plane fit R² = 1.00` · dimension line `tilt 6.67 µm per 1000 px` · left edge `≈ 80 µm higher` · right edge `0 µm` · `1 px = 0.363 µm`
- B heading: `B  Two illumination models agree on the per-cell correction`
- B in-panel: `Spearman 0.96 · Pearson 0.93` · `y = x` · `1.0 = no change` · `local model, 5–95 %: 0.71–1.52` · `polynomial 5–95 %: [PLACEHOLDER — presenter to supply]`
- C heading: `C  Fluorescence brightness tracks focal height`
- C in-panel: `Spearman 0.81 · Pearson 0.92 (n = 40)` · `higher side of the sample is the brighter side` · `monotone above ≈ 15 µm`
- Chip 1: `✓  Halves background non-uniformity — background CV 0.51 → 0.26`
- Chip 2: `✓  Not cell contamination — corr(field, cell density) = −0.10`
- Chip 3: `!  OPEN — the correction also absorbs a focal-tilt term. Disclose in methods: not purely optical.`
- Provenance (ANNOTATION, `INK-2`, under the strip): `Session 21 "Live&Dead" FL, 14,375 × 13,294 px mosaic · fl_channels.estimate_flatfield (method "local" / "polynomial", order 2) · app default method is "Smooth Polynomial" since 2026-07-17`
- Locator caption: `S## · REGISTER` — exact stage number "[PLACEHOLDER — presenter to supply]" from the F19 master rail.
- Takeaway: `Two independent illumination models agree on the per-cell correction and it halves background non-uniformity — but the gradient it removes is largely a sample tilt, so the correction is not purely optical.`

**Deliberately omitted**

- The raw-FL and cell-density micrographs of Fig 1 — the −0.10 number carries that check in one chip.
- The normalised illumination-field heatmap — its 57° gradient offset and corner structure is a second, secondary story.
- The ±30–50 % divisor histogram — the QUESTION field already states the magnitude.
- `estimate_flatfield`'s stride / sigma / dark-percentile parameters — the takeaway does not depend on them.
- The per-point FL labelling experiment that triggered this check — it is its own figure.

**Data / assets needed**

All under the local data directory, **not git-tracked** (the repo backs up code only):
- `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\data\targeting\flatfield_sanity\FIGURES.md` — the authoritative captions and every number above.
- `…\flatfield_sanity\fig2_illumination_vs_focalZ_S21.png` — panel (a) is the source for **A**, panel (c) for **C**. Re-run `…\flatfield_sanity\make_figures.py` to re-export at vector quality with the deck's axis labels.
- **Panel B does not exist yet.** `…\flatfield_sanity\ff_sanity_numbers.py` computes `dl` (local divisor) and `dp` (polynomial divisor) per cell and prints the 0.96 / 0.93 agreement, but its saved PNG is the raw/field/density triptych. The presenter must add a `dl` vs `dp` scatter to that script and re-run it.
- Source session: `…\data\targeting\sessions\Save_Session_21_Date_7_7_26.zip` (~1.6 GB, local only).
- Code reference (in-repo, read-only): `src\raman\imaging\fl_channels.py` — `estimate_flatfield`, `flatfield_divisor`, `correct_readouts`, `compute_readouts_dual`.
- Presenter must supply: the polynomial model's 5–95 % divisor range, the exact cell count plotted in B, and the F19 stage number for the locator.

**Prompt for a graphics AI**

Draw a flat, 16:9 scientific slide, 13.333 × 7.5 in, white `#FFFFFF` background, Inter type, no shadows or 3D. Title top-left, 28 pt: "Experiment 3 — Validating the fluorescence flat-field correction, and finding a sample tilt"; right-aligned "EXPERIMENT" and "F14" in `#5B6572`. Body splits 25 % / 75 %. Left: three stacked text fields with small caps kickers QUESTION, DESIGN, DECISION in `#5B6572`, body text `#1F2937`, separated by 1 px `#C7CDD6` rules. Right: three panels in a row, fill `#F5F7FA`, 1 px `#C7CDD6` border, lettered A, B, C outside their top-left corners. A: a cividis-ramped plane image, bright left to dark right, 40 white-edged circles scattered on it, axes "Mosaic X (px)" 0–14375 and "Mosaic Y (px)" 0–13294, colourbar "Focal Z (µm)" 0/40/80, dimension arrow "tilt 6.67 µm per 1000 px", note "Plane fit R² = 1.00". B: dense grey `#98A1AC` scatter along a dashed `#5B6572` y = x line, both axes 0.6–1.7 unitless flat-field divisor, note "Spearman 0.96 · Pearson 0.93". C: 40 blue `#2E74D9` dots rising from (0, 0.7) to (80, 1.9), x "Landmark focal Z (µm)" 0–85, y "Normalised illumination field (unitless, mean = 1)" 0.5–2.1, note "Spearman 0.81 · Pearson 0.92". Below, two teal `#0F766E` ✓ chips and one white chip outlined `#C0392B` with "!". Bottom bar: 3 px `#2E74D9` rule plus one 20 pt sentence.

---

### F15 — Experiment 4 — How many Raman points per cell are enough? One dense grid, every budget

**Section:** Experiment · **Priority:** core · **Type:** experiment card whose design panel shows the nested greedy prefixes on one gridded cell, with a schematic accuracy-vs-N curve marked as not-yet-measured

**Why this figure exists**

Every audience that sees the routine 5-points-per-cell target pattern asks the same question: why five? The honest answer is that nobody has measured it yet, and that a pre-registered experiment exists to find out — but the experiment sounds impossibly expensive until you see the trick. Without this picture, a listener assumes you must run a separate 1-point, 3-point, 5-point… acquisition per cell, which is 120 points per cell at a budget of 15 (`docs/planning/optimal_sensor_placement_raman_plan.md` §3). The figure shows why greedy mutual-information selection being *nested by construction* collapses that to 15: one dense hex lattice is acquired once, and every sparse budget is simulated by hiding measured points. It also has to be honest — the analysis is built and validated, but only on a synthetic fixture, so the knee and plateau on real cells are still blank.

**The one takeaway**

*Because greedy selection is nested by construction, one dense grid per cell simulates every sparse budget by hiding measured points — 15 points per cell instead of 120, and the whole accuracy-versus-N curve for free.*

**What it must show**

- **The routine sampler, for contrast.** A small cell glyph carrying 5 Raman points — `targeting.points_per_cell: 5` (`configs/config.yaml:179`). Caption: "Routine targeting: 5 points per cell — why five? unmeasured."
- **The design sampler.** One large cell glyph with a **hexagonal lattice**, pitch **3.0 µm**, points kept only inside the mask eroded by an edge margin of **1.5 µm** (`configs/config.yaml` `targeting.sensor_placement`: `grid_spacing_um: 3.0`, `grid_edge_margin_um: 1.5`, `lattice: "hex"`). Draw ~46 points: the panel warns when the sparsest cell has fewer than **46** (`src/raman/targeting/targeting_sensor_placement.py:504-506`); the plan's working figure is 36–50+ per cell (`src/raman/imaging/grid_sampling.py:1-11`).
- **Every one of those points is measured.** State it: "no separate sparse acquisition — every sparse scenario is simulated by hiding measured points" (plan §3).
- **The nested greedy prefix.** The first 15 points in greedy order carry an INK ring and a numeral 1…15; unringed points are the held-out test set at that N. Below the cell, a 15-square **greedy-order ribbon** with prefix brackets at **N = 1**, **N = 5**, **N = 15**, captioned "the N-point budget is the first N of one ordering". The nesting is unit-tested directly: `set(order[:k]) < set(order[:k+1])` and `order[:k] == order[:k+1][:k]` (`src/raman/analysis/test_field_reconstruction.py:185-192`).
- **The role swap.** One line: "a point is training or held-out depending on N, and switches as N grows."
- **The cost collapse.** Two bars, `120` vs `15` **points per cell**, labelled "each budget solved separately, 1+2+…+15 = n(n+1)/2" and "one nested greedy ordering" (plan §3).
- **Locked analysis** (all from the `field_reconstruction:` block of `configs/config.yaml`, fixed before any real data): krigeable target = first **3** pooled-PCA scores, `seed: 42`; secondary interpretable target = the **CH-stretch band, 2900 ± 80 cm⁻¹**; kernel = **ConstantKernel · Matérn(ν = 1.5) + WhiteKernel** over cell **area only** — wavenumber is never an interpolation axis; sweep **N = 1…15**, table rows **N ∈ {1, 3, 5, 8, 10, 15}**; a cell needs **≥ 15 held-out points** at the top N (so ≥ 30 grid points) or it is **skipped and counted** (`min_heldout: 15`); **2000** bootstrap resamples **across cells**.
- **Kernel provenance = leave-one-cell-out.** The length-scale used to score a cell is the median of the *other* cells' fitted length-scales; amplitude and noise are re-fit on the scored cell, because only the spatial autocorrelation *range* is the transferable, leaking quantity (`RESEARCH_NOTEBOOK.md`, 2026-07-19 Phase 2 entry).
- **The estimand is precision, not power.** 95 % CI half-width ≈ z·SD/√n on the across-cell mean R²; across-cell SD prior **0.10** (plan range 0.05–0.15), target half-width **0.05**, and "you could stop" is refused below **10 cells** (`configs/config.yaml` `field_reconstruction.power`; `src/raman/analysis/sensor_power.py`).
- **The outcome, honestly empty.** A schematic saturating accuracy-vs-N curve with the **knee** (smallest N with R²(N) ≥ **0.95·A**, A the fitted asymptote of R²(N) = A(1 − exp(−N/τ)), A bounded to [0, 1]) and the **plateau level A** both marked, both valued `[PLACEHOLDER — presenter to supply]`, and the whole plot stamped `SCHEMATIC — NOT MEASURED`. R² near zero or negative at N = 1–2 is correct, not a fault (plan §6) — draw the dip.
- **Status.** Analysis BUILT and merged 2026-07-19 (`src/raman/analysis/field_reconstruction.py` + the Results "Field Reconstruction" tab), validated on a **synthetic fixture only: 40 cells × 48 points × 668 wavenumbers, planted field recovered at mean R² ≈ 0.97 by N = 15, ~76 s** (`RESEARCH_NOTEBOOK.md` 2026-07-19). Fixture-only side note: greedy beats random by **+0.19 at N = 8** but **+0.005** near the knee, which is why the advantage is reported at its peak N, not at the knee.
- **Two caveats that must appear:** reconstruction scores the **eroded interior only** — the 1.5 µm margin removes exactly the periphery kriging is worst at; and one focal band of cells is a **spatially clustered convenience sample**, so the across-cell CI carries within-band variance only.
- *Derived, not quoted:* the 3.0 µm pitch is ≈ 2.3 × the laser-spot Ø of ~1.3 µm (1.22·λ/NA at 532 nm, NA 0.5, `configs/config.yaml:22-23,197`); the panel's own warning threshold is 2× (`targeting_sensor_placement.py:499-501`). Safe to print as "3.0 µm pitch ≈ 2.3 × the 1.3 µm spot".
- *Unverifiable — do not draw:* the cell line used for the sensor-placement cells. Draw a generic cell glyph and name no cell type.

**Layout**

Standard 16:9 card, 13.333 × 7.5 in. TITLE band top-left; section tag `EXPERIMENT` right-aligned on the same baseline; `F15` in ANNOTATION mono above it. Body runs y = 1.30–6.55 in. Four panels, letters `A`–`D` outside each panel's top-left corner.

**Panel A — DESIGN (left, columns 1–7, x ≈ 0.55–7.61 in, y 1.30–6.55, ~55 % of the canvas).** Reading top to bottom:
1. A one-row contrast strip at the top (~0.9 in tall): left, a 0.60 in cell glyph with 5 green points, label "Routine · 5 points/cell"; a plain `INK-2` arrow to the right; right, a 0.60 in cell glyph fully peppered with lattice points, label "This experiment · hex lattice, 3.0 µm pitch → 36–50+ points/cell".
2. The hero object (~2.6 in wide × 2.3 in tall, centred): one large cell glyph, its boundary and a fainter inner dashed line showing the 1.5 µm erosion, filled with a hex lattice of ~46 green disks. Fifteen of them carry a 2 px INK ring and a numeral 1…15 set just outside the disk. A short dimension line labels the pitch `3.0 µm`.
3. The greedy-order ribbon (~0.45 in tall, full panel width): 15 small squares in a row numbered 1…15 left→right; three brackets beneath spanning squares 1, 1–5 and 1–15, labelled `N = 1`, `N = 5`, `N = 15`.
4. The cost pair (~0.7 in tall): two horizontal bars sharing one axis, `120` (long) and `15` (short), axis label `Points acquired per cell (n points)`.

**Panel B — ANALYSIS, LOCKED BEFORE DATA (right column, x ≈ 7.91–12.78 in, y 1.30–2.95).** Six single-line entries, LABEL size, each a term in `INK` followed by its value in `INK-2`; config keys in JetBrains Mono.

**Panel C — OUTCOME (right column, y 3.21–5.15).** A single plot, no top/right spines, no gridlines. x-axis `Points per cell, N (n points)`, linear, range 1–15, ticks exactly at **1, 3, 5, 8, 10, 15** (the deliverable table rows). y-axis `Reconstruction accuracy, mean R² over 3 PCA components (unitless)`, range −0.2 to 1.0, ticks −0.2, 0, 0.5, 1.0 with the **0 tick explicitly labelled**. One dashed `INK-2` saturating curve that starts *below zero* at N = 1–2, rises, and flattens; a faint `NEUTRAL-1` envelope around it labelled "95 % CI, 2000 bootstrap resamples across cells". A vertical dashed rule at an unspecified mid-N with the label `Knee (N) = [PLACEHOLDER — presenter to supply]`; a horizontal dashed rule at the flat part labelled `Plateau R² (A) = [PLACEHOLDER — presenter to supply]`. `SCHEMATIC — NOT MEASURED` set inside the plot area, upper-left.

**Panel D — STATUS (right column, y 5.41–5.93, thin strip).** A `NEUTRAL-3` vertical-hatch BUILD-STATUS stripe along its bottom edge, the word `VALIDATED ON SYNTHETIC FIXTURE ONLY` in ANNOTATION caps at bottom-right, and two ANNOTATION lines of caveat text.

**Locator inset:** bottom-right, 2.60 × 0.52 in, its bottom edge at y = 6.55, sitting directly under panel D. Active segments = the PLAN stage that generates and exports the dense grid plus the MODEL stage that scores the curve. Caption: `S[PLACEHOLDER — presenter to supply] · PLAN + MODEL`.

**TAKEAWAY strip:** full width from y = 6.65, 0.45 in tall, 3 px left rule in `RAMAN-532`.

**Color & style application**

- `RAMAN-532` `#17A81A` — every lattice point and every routine target point, drawn as **filled disks** (state = acquired, §2.2), because in this design *all* grid points are measured. Also the takeaway strip's left rule.
- `INK` `#1F2937` — the 2 px ring + numeral marking the first 15 in the greedy order, the ribbon squares' stroke, axis lines, panel headings. The ring encodes *role* (this point is currently training data), never acquisition state.
- `CELL-EDGE` `#E8B10A` — the cell boundary, 2 px closed outline only, on all three cell glyphs (motif 1). The 1.5 µm erosion line is the same amber at 1 px dashed.
- `BF` fill `#E9EBEE` with `#8C9196` — cell interior fill.
- `INK-2` `#5B6572` — the dashed schematic curve, `SCHEMATIC — NOT MEASURED`, all `[PLACEHOLDER — presenter to supply]` strings, units, dimension lines, the routine→design arrow.
- `NEUTRAL-2` `#BFC6CF` (the 120-point bar) vs `NEUTRAL-4` `#6B7480` (the 15-point bar) — a non-semantic pair separated by value, not hue, each directly labelled; `NEUTRAL-1` `#DDE1E7` for the schematic CI envelope; `NEUTRAL-3` `#98A1AC` vertical hatch for the not-yet-measured build stripe.
- `PANEL` `#F5F7FA` fills with 1 px `RULE` `#C7CDD6` borders; `PAPER` `#FFFFFF` canvas. No shadows, no gradients, no rounded cards.
- Motifs reused: cell glyph (1), laser-spot/target disk (3), architecture BUILD-STATUS stripe (6.11), locator inset (§5). No fluorescence, no nucleus, no statistical register — this figure has no significance verdict to report.
- Dark variant: swap base tokens to the §2.1 dark column and `RAMAN-532` → `#3FD13F`, `CELL-EDGE` → `#F5C534`; hatch, dashes and layout unchanged.

**Annotations & callouts**

- Title: `Experiment 4 — How many Raman points per cell are enough? One dense grid, every budget`
- Panel A head: `DESIGN — one dense acquisition, every budget`
- A, contrast strip: `Routine · 5 points/cell (points_per_cell: 5)` → `This experiment · hex lattice, 3.0 µm pitch → 36–50+ points/cell`
- A, on the cell: `3.0 µm pitch (≈ 2.3 × the 1.3 µm laser spot)` · `1.5 µm edge margin — scored over the eroded interior only` · `Every point is measured. The ring says which 15 the model may see.`
- A, ribbon caption: `Greedy order, one sequence per cell. The N-point budget is the first N. Nested by construction: the best-3 set is the first 3 of the best-8 set.`
- A, cost bars: `Each budget solved separately: 1+2+…+15 = 120 points/cell` · `One nested greedy ordering: 15 points/cell` · axis `Points acquired per cell (n points)`
- Panel B head: `ANALYSIS — locked before any real data`; entries: `Target — first 3 pooled-PCA scores (seed 42); secondary CH-stretch band 2900 ± 80 cm⁻¹` · `Kernel — ConstantKernel · Matérn(ν = 1.5) + WhiteKernel, kriged over cell area (µm²) only` · `Selection — nested greedy mutual information (Krause–Singh–Guestrin), (1 − 1/e) bound` · `Sweep — N = 1…15; table rows N ∈ {1, 3, 5, 8, 10, 15}` · `Kernel provenance — leave-one-cell-out: length-scale = median of the OTHER cells` · `Precision, not power — 95 % CI half-width ≈ z·SD/√n; SD prior 0.10, target 0.05; no "stop" verdict under 10 cells`
- Panel C head: `OUTCOME — accuracy vs N`; in-plot: `SCHEMATIC — NOT MEASURED` · `Knee = smallest N with R²(N) ≥ 0.95·A` · `Knee (N) = [PLACEHOLDER — presenter to supply]` · `Plateau R² (A) = [PLACEHOLDER — presenter to supply]` · `R² ≤ 0 at N = 1–2 is correct: one point is worse than the cell mean` · `95 % CI, 2000 bootstrap resamples across cells`
- Panel D head: `STATUS`; body: `Analysis built and merged 2026-07-19; validated on a synthetic fixture only — 40 cells × 48 points × 668 wavenumbers, planted field recovered at mean R² ≈ 0.97 by N = 15 (~76 s).` · `Caveats: eroded interior only; one focal band is a spatially clustered convenience sample, so the CI carries within-band variance only.` · stripe caption `VALIDATED ON SYNTHETIC FIXTURE ONLY`
- Locator caption: `S[PLACEHOLDER — presenter to supply] · PLAN + MODEL`
- Takeaway: `One dense grid per cell simulates every sparse budget: 15 points instead of 120, and the whole accuracy-versus-N curve comes free.`

**Deliberately omitted**

- A separate QUESTION panel — the title already asks the question.
- The maximin and random comparison orderings, and the +0.19-at-N=8 greedy-vs-random gain as a chart — fixture-only, and a second curve would double the panel's objects; keep it as one status line.
- The full deliverable-table columns (`N | Mean R² | Across-cell SD | 95 % CI | Normalized RMSE | Mean kriging SD | Cells (n)`) — a table belongs on the results slide, not the design slide.
- The companion marginal-gain knee (`marginal_gain_thresh: 0.01`) — computed but deliberately not the headline.
- Nuclear-vs-cytoplasmic scoring, jitter for variogram estimation, and `GRID_ALGO_VERSION` provenance — real but off-takeaway.

**Data / assets needed**

- **Preferred, makes the drawing real:** one actual exported grid for a single cell — the frozen `block['exported']` lattice from a session's `sensor_placement` block (`src/raman/targeting/sensor_placement.py:178-189`) — plus the greedy order for those coordinates from `greedy_mi_order()` in `src/raman/analysis/field_reconstruction.py:365-397`. Then the ~46 point positions and the numerals 1…15 are real geometry, not drawn by hand.
- **Required to remove the two placeholders:** a real-cell accuracy-vs-N run — the Results "Field Reconstruction" tab's *Export Table CSV*, giving the knee N and plateau R² with its 95 % CI. No such run exists in the repo as of 2026-07-20; until it does, both stay as `[PLACEHOLDER — presenter to supply]` and the `SCHEMATIC — NOT MEASURED` stamp stays on.
- **Optional:** the stage number for the locator rail, from the deck's own S1–S18 master workflow (F19).
- Everything else is schematic and fully specified by `configs/config.yaml` (`targeting.sensor_placement`, `field_reconstruction`, `field_reconstruction.power`) and `docs/planning/optimal_sensor_placement_raman_plan.md`.

**Prompt for a graphics AI**

Draw a flat, 13.333 × 7.5 in white (#FFFFFF) scientific slide, Inter font, titled "Experiment 4 — How many Raman points per cell are enough? One dense grid, every budget", with "EXPERIMENT" right-aligned on the title baseline. Left 55 %: panel A, "DESIGN — one dense acquisition, every budget", on a #F5F7FA panel with a 1 px #C7CDD6 border. Inside, top: a small amber-outlined (#E8B10A, 2 px) cell with 5 filled green (#17A81A) dots labelled "Routine · 5 points/cell", a grey (#5B6572) arrow, then a densely dotted cell labelled "This experiment · hex lattice, 3.0 µm pitch → 36–50+ points/cell". Centre: one large amber-outlined cell, pale grey fill (#E9EBEE), filled with a hexagonal lattice of about 46 green dots; fifteen dots carry a 2 px dark (#1F2937) ring and a small numeral 1–15. Below it, a row of 15 numbered squares with brackets marked "N = 1", "N = 5", "N = 15". Bottom: two grey horizontal bars labelled "120" (#BFC6CF) and "15" (#6B7480), axis "Points acquired per cell (n points)". Right 40 %: a text panel of locked settings, then a plot, axes "Points per cell, N (n points)" (ticks 1, 3, 5, 8, 10, 15) and "Reconstruction accuracy, mean R² over 3 PCA components (unitless)" (−0.2 to 1.0), showing one dashed grey saturating curve dipping below zero at N = 1–2, stamped "SCHEMATIC — NOT MEASURED", with dashed markers labelled "Knee (N) = [PLACEHOLDER — presenter to supply]" and "Plateau R² (A) = [PLACEHOLDER — presenter to supply]". No 3D, no shadows, no gradients, no icons.

---

### F16 — Experiment 5 — Cross-session re-acquisition: a within-sample storage QC, deliberately not a biology claim

**Section:** Experiment · **Priority:** supporting · **Type:** experiment card with a visit timeline over one coverslip and a two-column 'confounds retired vs remaining' strip

**Why this figure exists**

The audience's question is "you measured the same sample on different days — how is that not just instrument drift, or the biology of aging?" This is the one slide in the deck where the project visibly *narrowed its own claim*: the estimand was cut from a cross-sample biology-of-aging result down to a within-sample storage QC, and that single act of scoping dissolved two confounds outright (instrument/substrate drift, pseudoreplication) while a third was killed by design (re-measuring cells as an anchor). Without it, a talk either overclaims — sounding like an aging study on n = 1 sample — or the presenter mumbles a caveat and loses the methodological credit. The figure also has to be honest in the other direction: three confounds genuinely remain, and no storage-time result exists yet, so the slide is a design slide, not a results slide.

**The one takeaway**

*Returning to the same glued coverslip on later dates asks whether this sample's Raman distribution drifts with storage — judged against each visit's own background, with three confounds retired by scoping and three still open.*

**What it must show**

- **One coverslip, reused** — a well is one glass coverslip glued to a microscope slide; the *same brightfield file* is reused every visit, so cell identity, outlines, nucleus masks and exclusions are frozen in BF-pixel space. Only the pixel→stage transform and focal Z are re-fit. (`docs/superpowers/specs/2026-07-15-cross-session-reacquisition-design.md` §1–§2)
- **Different region each visit** — "a few hundred in one region on day 0, a few hundred more in *different* regions every other day"; the candidate pool is segmented cells minus the union of all prior `measured_cell_ids` (auto-exclude default, measured cells greyed). Per-visit n: `[PLACEHOLDER — presenter to supply] (n cells)`. (spec §1, §7)
- **Per-visit blank is the reference** — each round's cells are read net of *that round's own* measured background, never a pooled or day-0 one; a round with no blank of its own returns `None` rather than borrowing another's. The blank's own cross-visit drift *is* the instrument/substrate monitor. (`src/raman/analysis/storage_qc.py:20-38`; `src/raman/imaging/background.py:14-36`)
- **The rejected option** — re-measuring the same cells as a drift anchor is rejected: re-hitting a cell with 532 nm measures *laser dose*, not storage. (spec §7, Herb's call)
- **The trend test** — for ≥3 timepoints, Jonckheere–Terpstra per wavenumber (ordinal trend, unlike Kruskal–Wallis), fed as the **null-centred** z into the project's max-stat FWER / permutation-FDR finalizer, never Benjamini–Hochberg; RAW and preprocessed co-primary; effect size is bounded τ ∈ [−1, 1], not z. Raw JT null mean = (N² − Σn_k²)/4, so uncentred the `abs()` two-tailing is a no-op and a storage-driven *decrease* goes undetected. Rounds sharing a calendar date pool into one timepoint. (`src/raman/analysis/storage_qc.py:196-301`; RESEARCH_NOTEBOOK.md 2026-07-16)
- **Three confounds retired** — instrument/substrate drift (contemporaneous blank); pseudoreplication / "n = 1 sample" (cell-level permutation *is* the QC question, no cross-sample generalisation claimed); laser-dose anchor (rejected by design). (spec §0, §11)
- **Three confounds remaining** — region↔time (each visit is a different patch; the disjoint-region warning has **no data source** — `coverslip_region` is never set or read in production, `is_disjoint` has no caller); cell-selection bias (auto-exclude consumes the easy/central/bright cells first; `balance_report()` reports a standardized difference but the pass threshold is left to the caller); FL-label bleaching (Fixable Blue fades over storage, so a day-0 gate on a day-21 cell is a *time-correlated* mislabelling — `fl_gate_applies()` blocks it and counts drops in `n_gate_out_of_round`, but nothing calls it with a real `fl_round` yet). (spec §0, §7, §10-11; `src/raman/core/acquisition_session.py:229-244`; `src/raman/analysis/analysis_ingest.py:196-219`; RESEARCH_NOTEBOOK.md 2026-07-16)
- **Status, stated on the slide** — engine built (Phases 1–3 Qt-free logic, `storage_qc.py`), but the draft→commit round workflow is **not reachable from the app**, and no storage-time result appears in the notebook. Result: `[PLACEHOLDER — presenter to supply]`.

**Layout**

13.333 × 7.5 in. TITLE band top-left: "Experiment 5 — Cross-session re-acquisition: a within-sample storage QC"; right-aligned section tag `EXPERIMENT`; `F16` in ANNOTATION mono above it. Body 1.30–6.55 in, split **7 + 5** columns (gutter 0.30 in).

**Panel A (left, 7 cols, ≈55 % of canvas) — DESIGN.** Top two-thirds: one plan-view coverslip square, ≈2.9 × 2.9 in, centred in the panel, labelled `One glued coverslip — 10 × 10 mm · same brightfield file every visit`. Inside it three non-overlapping rounded-free rectangular regions at different positions (upper-left, lower-right, upper-right), each ≈0.75 × 0.6 in, each holding a scatter of 8–10 small filled green disks (acquired Raman points, not to scale). Bottom third: a horizontal time axis spanning the panel width, `Storage time (days from first visit)`, ticks at `Day 0`, `Day +2`, `Day +4`; a thin leader line rises from each tick to its region. Sitting on each tick, a dashed empty square = that visit's blank. One small callout at the coverslip's lower-left: a hatched, ✕-marked cell glyph, `measured → auto-excluded from every later visit`. One dashed crimson arrow with a ✕ at midpoint loops from region 1 back onto itself between Day 0 and Day +2 = the rejected re-measure anchor. Panel A footer: one ANNOTATION line stating the trend test.

**Panel B (right, 5 cols, ≈30 %) — CONFOUNDS**, height stops at y = 5.93 in to clear the locator inset. Two equal sub-columns, headers in HEAD caps: `RETIRED BY SCOPING` / `STILL OPEN`. Three rows each; every row = badge + one LABEL-weight name + one ANNOTATION line of reason. Row order (left col, top→bottom): Instrument + substrate drift · Pseudoreplication (n = 1 sample) · Laser-dose anchor. Right col: Region ↔ time · Cell-selection bias · FL-label bleaching. The bleaching row carries two 0.24 in fluorescence tiles (bright → faint) with `Day 0` / `Day +N` beneath. Panel B footer: the status chip.

Reading order: coverslip → timeline → rejected arrow → confounds strip → takeaway. **Locator inset** bottom-right, 2.60 × 0.52 in: 18-segment rail, active run = the F19 stages covering re-registration through re-join, caption `S##–S## · REGISTER–RE-JOIN` (numbers from F19; if unfixed, print `[PLACEHOLDER — presenter to supply] · REGISTER–RE-JOIN`). **Takeaway strip** from y = 6.65 in, 3 px left rule in `FIX` `#0F766E`.

**Color & style application**

- Coverslip: `BF` stroke `#8C9196`, fill `#E9EBEE` — the sample itself, unstained substrate.
- Visit regions: `NEUTRAL-1` `#DDE1E7` fill, 1 px `RULE` `#C7CDD6` border — non-semantic containers; distinguished by position and direct label (`Visit 1` / `Visit 2` / `Visit 3`), never by hue.
- Acquired Raman points: `RAMAN-532` `#17A81A` filled disks with a 1 px `PAPER` halo (motif 3, acquired state), annotated `not to scale`.
- Per-visit blank: `BLANK` motif — no fill, `#5B6572` 1.5 px dashed outline. Emptiness is the encoding; it is the cell-free reference.
- Auto-excluded cell: `CELL-EDGE` `#E8B10A` 2 px outline (motif 1) with `EXCLUDED` `#98A1AC` 45° hatch fill + `✕`.
- Rejected re-measure path: `PROBLEM` `#C0392B` 2 px dashed arrow, `✕` at midpoint, reason in ANNOTATION `PROBLEM` (motif 7, forbidden path).
- Retired column: `FIX` `#0F766E` badge, white `✓` (motif 9). Open column: problem-badge geometry with `PANEL` `#F5F7FA` fill, 1.5 px `PROBLEM` outline, `!` and the word `OPEN` in `PROBLEM`.
- Bleaching tiles: `FL1` `#2E74D9` at 35 % tint then ~10 % tint, 1 px `FL1` border — the live/dead stain channel, drawn as two discrete tiles (no gradient).
- Type: Inter throughout; `storage_qc.jt_trend_test()`, `fl_gate_applies()`, `balance_report()`, `coverslip_region` in JetBrains Mono at the surrounding step. Everything flat, 1 px hairlines, no shadows.

**Annotations & callouts**

- Panel A head: `DESIGN — one coverslip, one visit per timepoint`
- Coverslip label: `One glued coverslip — 10 × 10 mm · same brightfield file every visit (cell IDs, outlines, exclusions frozen)`
- Region labels: `Visit 1`, `Visit 2`, `Visit 3` · beneath each: `new cells only`
- Axis title: `Storage time (days from first visit)` · ticks `Day 0`, `Day +2`, `Day +4` · under axis: `plan: day 0, then every other day; acq_date is operator-confirmed, never inferred`
- Blank glyph label (once): `that visit's own blank — the reference; never pooled, never day-0`
- Excluded callout: `measured → auto-excluded from every later visit`
- Rejected path: `REJECTED — re-measuring the same cells measures laser dose, not storage`
- Points annotation: `Raman points, not to scale` · per-visit n: `n per visit (n cells) = [PLACEHOLDER — presenter to supply]`
- Panel A footer: `≥3 visits → Jonckheere–Terpstra per wavenumber on the null-centred z, into max-stat FWER / permutation-FDR (never BH); τ ∈ [−1, 1] (unitless), RAW + preprocessed co-primary. Uncentred, JT's null mean (N² − Σn_k²)/4 makes abs() a no-op and a storage-driven decrease invisible. storage_qc.jt_trend_test()`
- Panel B head: `CONFOUNDS` · sub-heads `RETIRED BY SCOPING` / `STILL OPEN`
- Retired rows: `Instrument + substrate drift` — `each visit read against its own blank` · `Pseudoreplication (n = 1 sample)` — `cell-level permutation IS the within-sample question` · `Laser-dose anchor` — `re-measuring cells rejected by design`
- Open rows: `Region ↔ time` — `different patch each visit; disjoint-region warning has no data source (coverslip_region unset)` · `Cell-selection bias` — `auto-exclude takes the easy cells first; balance_report() std-diff, threshold not baked in` · `FL-label bleaching` — `Fixable Blue fades along the study variable; fl_gate_applies() guards it, no round records when FL was imaged`
- Status chip: `NO RESULT YET` · sub-line: `Engine built (storage_qc.py); the draft→commit round workflow is not reachable from the app. Storage-time outcome: [PLACEHOLDER — presenter to supply]`
- Takeaway: `Scoping the question to one sample retired three confounds; three remain, and the readout is judged against each visit's own background.`

**Deliberately omitted**

- The re-registration metrology (LOO/PRESS gate, in-sample RMS 3.8 µm vs held-out 10.0 µm) — that is the other half of the feature and its own figure.
- One-cell-one-round enforcement and the interrupted-round sidecar — covered by the rounds-lifecycle figure.
- Variance components and `background_vs_cell_drift()` — diagnostics, not the scoping story.
- The ~37 ms/permutation cost (~6 min at n_perm = 10 000) — an engineering fact, belongs in speaker notes.
- Any accuracy/effect number — none exists in the repo; a plotted trend would be fabrication.

**Data / assets needed**

None measured — the figure is schematic by necessity. If the presenter wants real geometry: a brightfield tiff of the well plus the per-visit `coverslip_region` polygons (not persisted today, so likely hand-drawn). Presenter must supply, if they exist at all: the actual visit dates, cells per visit, and any storage-time outcome — otherwise every one of those stays as the literal `[PLACEHOLDER — presenter to supply]` string. Repo sources for the text: `docs/superpowers/specs/2026-07-15-cross-session-reacquisition-design.md` (§0, §1, §2, §4.4, §7, §10, §11), `src/raman/analysis/storage_qc.py`, `src/raman/core/acquisition_session.py`, `src/raman/imaging/background.py`, `RESEARCH_NOTEBOOK.md` (2026-07-16 entries).

**Prompt for a graphics AI**

Flat vector 16:9 slide, 13.333 × 7.5 in, white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left "Experiment 5 — Cross-session re-acquisition: a within-sample storage QC"; "EXPERIMENT" top-right. Left panel (55 % width): a plan-view square coverslip, stroke `#8C9196`, fill `#E9EBEE`, labelled "One glued coverslip — 10 × 10 mm · same brightfield file every visit"; inside it three separate grey `#DDE1E7` rectangles labelled "Visit 1/2/3", each dotted with small filled green `#17A81A` disks. Below, a horizontal axis "Storage time (days from first visit)" with ticks "Day 0", "Day +2", "Day +4"; a thin leader joins each tick to its rectangle, and each tick carries an empty dashed `#5B6572` square labelled "that visit's own blank". A dashed crimson `#C0392B` arrow with a ✕ loops back to Visit 1: "REJECTED — re-measuring the same cells measures laser dose, not storage". Right panel: two columns, "RETIRED BY SCOPING" (teal `#0F766E` ✓ badges: instrument drift, pseudoreplication, laser-dose anchor) and "STILL OPEN" (white badges outlined crimson with "!": region ↔ time, cell-selection bias, FL-label bleaching). Bottom strip: takeaway sentence with a 3 px `#0F766E` left rule.

---

> **REVISION: MERGE→F67** — Stain-artifact gate appeared four times. F67 is the only telling with a distinct claim (mask derived inside CV folds, frozen crop order). F17 is an experiment card for a screen never run; F41 is F47+F67 repeated in Methods.

### F17 — Experiment 6 — The stain-artifact screen: proving the model did not just learn the dye

**Section:** Experiment · **Priority:** supporting · **Type:** experiment card with a wavenumber axis coloured by the four verdict states and the ±Δ equivalence band drawn around zero

**Why this figure exists**

The first question any sceptical spectroscopist asks about virtual staining is "did your model learn the cell, or did it learn the dye?" — because a model trained on stained cells can key on the stain's or the fixative's *own* Raman footprint, a feature that is absent the moment the model is deployed on unstained cells, silently inflating apparent performance (`docs/research/2026-07-15-lab-summary-challenges-and-approach.md:25-28`). The naive answer — "we ran a difference test and nothing came up significant" — is exactly the answer that does not survive a committee, because a non-significant test cannot certify absence; it may just be underpowered. This figure shows the project's actual answer: two complementary per-wavenumber tests over the whole spectrum, one to *detect* and one to *certify*, against a margin Δ fixed before the data are seen. It is also the slide that retroactively justifies eight of the plate's twenty-four wells: columns 1 and 4 are unstained controls that exist only for this screen and cannot be retrofitted afterwards (`docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md §1`; program plan gap 21). Without it, the whole platform rests on an assumption the audience has already spotted.

**The one takeaway**

*Every stain is screened stained-versus-unstained at every wavenumber with both a detection test and an equivalence test, so "no artifact" is a demonstrated verdict with a number on it — never an assumption.*

**What it must show**

- **The threat, in one line** — "predicting a stain from label-free Raman risks learning the stain/fixation's *own* spectral footprint — features **absent at deployment** (unstained cells)" (`docs/superpowers/specs/2026-07-15-ml-tab-design.md:153`, verbatim-adjacent).
- **The paired design** — matched stained vs unstained cells from the **same batch**. Unstained controls are plate columns **1 and 4**, i.e. wells **A1 B1 C1 D1 / A4 B4 C4 D4 = 8 of 24** (protocol §1 table, lines 21–28). The stained partner shares dose row and harvest half. Extension **4.M3** specifies the permutation be **within-batch / block-restricted**, plus a **well-swapped negative control** (`docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md:492-494`).
- **Test 1 — DETECTION.** Two-tailed per-wavenumber permutation test, **N = 10,000**, α **0.05**, over the whole spectrum because a stain's footprint location is not known a priori. At the crop gate it uses the **more sensitive permutation-FDR** (`group_stats.fdr_sig`), **not** the conservative max-stat FWER, because the costs are asymmetric: a retained artifact poisons every downstream prediction, a wrongly cropped band loses a little signal (ml-tab-design:156; defaults verified at `src/raman/analysis/group_stats.py:146`, field at `:40`).
- **Test 2 — CERTIFICATION.** Per-wavenumber **equivalence (TOST) via the CI duality**: equivalent where the **(1 − 2α) percentile-bootstrap CI** on the stained−unstained difference lies entirely inside **±Δ**. Literal rule in code: `equiv_sig = (ci_lo > -marg) & (ci_hi < marg)` (`group_stats.py:292`; defaults `n_boot = 2000`, `alpha = 0.05` at `:224-226`; ml-tab-design:157).
- **Δ is pre-registered, once, never tuned** — **Δ = 0.2 × (per-wavenumber biological SD)**, in post-preprocessing **L2-normalised** units (ml-tab-design:158). Its numeric value on screen data is `[PLACEHOLDER — presenter to supply]`.
- **The four-state verdict map** (ml-tab-design:160), exactly these words: **certified clean** (CI inside ±Δ) · **artifact confirmed** (significant *and* not equivalent → crop candidate) · **negligible difference** (significant but < Δ → do **not** crop) · **underpowered** (neither → inconclusive, **never** silently called clean).
- **The axis is real.** Tested window = the pipeline's single contiguous crop **`crop_range: [370.0, 3100.0]` cm⁻¹** (`configs/config.yaml:60`), which keeps **668 of the 1024 native detector samples** on the operator's real data — no decimation anywhere (`RESEARCH_NOTEBOOK.md:2211-2218`).
- **Multiplicity, handled asymmetrically** — FDR across the wavenumbers for detection; for certification the **union-intersection** property means a whole-spectrum clean claim holds only if *every* wavenumber passes, which is already conservative, so no inflation correction (ml-tab-design:159).
- **Pre-registered expectation** — for **Fixable Blue** (UV-excited ~350 nm ex / ~450 nm em, spectrally separate from 532 nm Raman): **certified clean, empty mask — demonstrated, not assumed** (ml-tab-design:160).
- **What happens if it fails** (one line only): the crop is derived **inside each CV fold from train-only cells**; **SHAP is verify-only and never decides the mask**; the mask is stored as **physical cm⁻¹ intervals, never column indices**, and `predict()` **refuses on a fingerprint mismatch** (ml-tab-design:162, 173).
- **STATUS, on the slide** — **SPECIFIED, NOT BUILT**. "There is no supervised ML in the shipped app" (ml-tab-design:24); a repo-wide grep of `src/` for `stain_artifact` / `stain-artifact` returns **no hits**. **No stained-vs-unstained screen result exists** — present as a plan.
- **The machinery is not vapour, though** — the same equivalence test already ran in the shipped Ask tab: **"259 cells paired; EQUIVALENT at 365 of 668 wavenumbers (Cohen's d = 0.5)"** (`RESEARCH_NOTEBOOK.md:2276-2277`). Print this only under a `precedent, not a stain screen` qualifier.
- **Unverified → placeholders:** cells per arm, n_boot for the screen, the numeric Δ, and any verdict counts.

**Layout**

Canvas 13.333 × 7.5 in, margins per §5. Title band top-left: "Experiment 6 — The stain-artifact screen: proving the model did not just learn the dye"; `F17` in ANNOTATION mono top-right, section tag `EXPERIMENT` right-aligned beneath it. Body y = 1.30–6.55 in. Reading order strictly A → B → C → D → E.

**Row 1 — y 1.30–2.90 in (1.60 in tall), three panels across, each 3.88 in wide, 0.30 in gutters.**
- **A · QUESTION** — text only. The threat sentence, then the reason a single test is not enough.
- **B · DESIGN** — a small paired-well graphic lifted from the plate map: two columns of four wells, 0.34 in diameter, 0.13 in apart. Left column = the four **unstained** wells `A1 B1 C1 D1`, drawn as `BLANK` (no fill, dashed outline). Right column = their **stained** partners `A3 B3 C3 D3`, drawn as the fluorescence-tile motif. Four short horizontal `↔` pairing bars between them, one per dose row, with a single bracket label to the right.
- **C · MEASUREMENT** — text only: unit of comparison, the frozen preprocessing chain, and the tested window.

**Row 2 — y 3.16–5.66 in (2.50 in tall): D · ANALYSIS, the hero, full live width 12.23 in.** Inside its 0.18 in padding:
- Plot area 11.5 × 1.55 in. **x = `Raman shift (cm⁻¹)`, 370 → 3100**, six ticks at 500 · 1000 · 1500 · 2000 · 2500 · 3000, plus end caps labelled `370` and `3100`. **y = `Stained − unstained mean difference (L2-normalised, unitless)`**, symmetric about zero, **only three y ticks: `+Δ`, `0`, `−Δ`** — no numeric y scale is drawn, because none is measured.
- A horizontal **±Δ equivalence band** spanning the full x range, centred on zero, height ≈ 40 % of the plot height, with dashed 1 px upper and lower edges labelled `+Δ` / `−Δ` at the right.
- A 1 px solid zero line, labelled `0` at the left.
- A **schematic difference trace**: a 1.5 px dashed centre line with a **bootstrap-CI ribbon** around it that visibly widens in one region. It crosses the band three times so all four verdicts occur. The words `SCHEMATIC — NOT MEASURED` sit inside the plot area, upper-left, at ANNOTATION size.
- **The verdict strip**: a 0.26 in tall ribbon immediately beneath the x-axis, same width, segmented along wavenumber, each segment filled by its verdict state. Every state's first occurrence carries a 0.12 in leader up-or-down to a two-line direct label (state word in caps + its consequence).
- Three teaching callouts on the trace, each a short leader to the CI at that x: `CI inside ±Δ`, `CI outside ±Δ and excludes 0`, `CI wider than ±Δ`.
- Panel footer line, ANNOTATION: the tested-window provenance.

**Row 3 — y 5.92–6.55 in (0.63 in tall).** **E · PRE-REGISTERED CRITERION & STATUS**, cols 1–8 (7.60 in wide): two LABEL-size lines of decision rule, with a 4 px vertical-hatched build-status stripe along the block's bottom edge and `SPECIFIED, NOT BUILT` in ANNOTATION caps at its bottom-right. The **locator inset** occupies the reserved bottom-right corner, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y 6.55: 18-segment rail, the **MODEL**-phase group filled, caption `S## · MODEL` where `##` is copied from F19's master rail (deck-internal cross-reference — take the number from F19, do not invent one).

**Takeaway strip** from y 6.65 in, height 0.45 in, 3 px `SIG` left rule.

Approximate canvas share: hero D ≈ 45 %, row 1 ≈ 28 %, row 3 + inset ≈ 10 %, title + takeaway ≈ 17 %.

**Color & style application**

- **`EQUIV` `#E1D8EC`** — two jobs, both licensed: the drawn **±Δ band** (§2.3 requires EQUIV always be paired with the drawn band) and the **certified-clean** segments of the verdict strip, no hatch.
- **`SIG` `#6A3D9A`** — solid fill for **artifact-confirmed** segments, and the takeaway strip's 3 px left rule (the figure's dominant semantic colour).
- **`SIG` + `EQUIV`-tint hatch at −45°** — the **negligible-difference** state (significant *and* equivalent), per the §3 fixed hatch table.
- **`INCONCL` (`#F5F7FA` fill + `NEUTRAL-3` `#98A1AC` dotted outline)** — the **underpowered** segments. Against the `PANEL` fill these read as a *hole* in the certificate, which is the intended reading; the dotted outline plus the direct word label carries the distinction from `EQUIV`, since the two are too close in L* to rely on lightness alone.
- **`INK-2` `#5B6572`** — the schematic difference trace (dashed 1.5 px), the `SCHEMATIC — NOT MEASURED` note, axis units, all annotation. **`NEUTRAL-2` `#BFC6CF`** — the bootstrap-CI ribbon, 1 px `NEUTRAL-3` edges. **`INK` `#1F2937`** — type, axis lines, the zero line.
- **`BLANK` (no fill, `#5B6572` 1.5 px dashed)** — the eight unstained control wells in panel B. Emptiness is the encoding, and it is literally what the arm is.
- **`FL1` `#2E74D9`** — the stained partner wells, drawn **only** as the fluorescence-tile motif (0.30 in square, 35 % tint, 1 px `#2E74D9` border) with a direct text label. **`FL2` magenta is deliberately absent from this figure**: §3 names FL2-vs-SIG as the one genuinely weak deuteranopia pair and forbids their co-occurrence, so the senescence arm is named in text only and the drawn pairing uses Live/Dead — which is also the stain whose expected verdict the spec pre-registers.
- **`RAMAN-532` `#17A81A`** — one use only: a 0.9 × 0.22 in spectrum sparkline in panel C standing for "one preprocessed per-cell spectrum".
- **`NEUTRAL-3` `#98A1AC` vertical hatch** — the BUILD-STATUS stripe on panel E (§6.11, vertical = planned/not built).
- **`PANEL` `#F5F7FA`** fills with 1 px **`RULE` `#C7CDD6`** borders on all five panels. No `PROBLEM` crimson anywhere: nothing here is a defect, it is a screen.
- Motifs reused: fluorescence tile (§6.4), spectrum sparkline (§6.4), build-status stripe (§6.11), BLANK control encoding (§2.2), the ±Δ band + EQUIV pairing (§2.3).

**Annotations & callouts**

- A heading: `QUESTION` — body: `Did the model learn the cell, or the dye?` / `A model trained on stained cells can key on the dye's own Raman footprint — a feature absent at deployment on unstained cells.` / `A non-significant difference cannot certify absence. It may only be underpowered.`
- B heading: `DESIGN — the unstained control arm` — column headers `Unstained (cols 1/4)` and `Stained (cols 3/6)`; well labels `A1 B1 C1 D1` and `A3 B3 C3 D3`; bracket: `matched: same dose · same day · same batch`; footer: `8 of 24 wells are unstained controls — cannot be retrofitted after acquisition.` / `Screen runs per stain: Live/Dead (cols 3/6), Senescence (cols 2/5).`
- C heading: `MEASUREMENT` — `Per-cell preprocessed spectra, both arms.` / `Despike → crop 370–3100 cm⁻¹ → arPLS (λ = 1e6) → Savitzky-Golay (9, 3) → L2` / `668 of 1024 detector samples tested · no decimation` / `n cells per arm — [PLACEHOLDER — presenter to supply]`
- D heading: `ANALYSIS — two tests at every wavenumber` — axis titles `Raman shift (cm⁻¹)` and `Stained − unstained mean difference (L2-normalised, unitless)`; in-plot note `SCHEMATIC — NOT MEASURED`; band edge labels `+Δ` / `−Δ`; band caption `Δ = 0.2 × per-wavenumber biological SD (pre-registered, never tuned) · value [PLACEHOLDER — presenter to supply]`.
- D verdict-strip direct labels: `CERTIFIED CLEAN` / `CI inside ±Δ` · `ARTIFACT CONFIRMED` / `significant, not equivalent → crop candidate` · `NEGLIGIBLE` / `significant but < Δ → do not crop` · `UNDERPOWERED` / `inconclusive — never called clean`.
- D trace callouts: `CI inside ±Δ` · `CI outside ±Δ and excludes 0` · `CI wider than ±Δ`.
- D footer: `Detection: two-tailed permutation, N = 10,000, α = 0.05, permutation-FDR (not max-stat FWER) — group_stats.fdr_sig` / `Certification: (1 − 2α) percentile-bootstrap CI, n_boot = [PLACEHOLDER — presenter to supply] — group_stats.ci_lo / ci_hi`
- E: `Whole-spectrum "clean" holds only if EVERY wavenumber passes equivalence (union–intersection — already conservative, no multiplicity inflation).` / `Pre-registered expectation, Fixable Blue (~350 nm ex / ~450 nm em, spectrally separate from 532 nm): certified clean, empty mask.` / `If confirmed: crop derived in-fold from train-only cells; SHAP verify-only; mask stored as cm⁻¹ intervals, never column indices.`
- E status caption: `SPECIFIED, NOT BUILT · no screen result exists in the repo`
- Precedent footnote, ANNOTATION `INK-2`: `Same equivalence machinery already run in the Ask tab: "259 cells paired; EQUIVALENT at 365 of 668 wavenumbers (Cohen's d = 0.5)" — precedent, not a stain screen.`
- Takeaway strip: `Every stain is screened at every wavenumber by a detection test AND an equivalence test — so "no artifact" is demonstrated, not assumed.`

**Deliberately omitted**

- The five-step masked-preprocessing recipe (resample → arPLS → crop → L2 → predict) — it only matters *after* a confirmed artifact, and the pre-registered expectation is an empty mask; give it its own Methods figure.
- Confound residualization, gradient-reversal, IRM and the rejected alternatives (ml-tab-design §10.1(5)) — all gated on ≥2 batches, and they would double the panel count.
- Any real spectrum, band assignment, or peak label — the axis here is a verdict axis, not a spectrum.
- Numeric y-axis values and verdict counts — none are measured; drawing plausible ones would be the exact failure this figure exists to prevent.
- The full plate map — F02 owns it; only the paired control columns are lifted here.

**Data / assets needed**

None to draw it — the figure is fully schematic and every printed constant is verifiable in the repo: `docs/superpowers/specs/2026-07-15-ml-tab-design.md` (§10.1, lines 151–173; current-state line 24), `docs/research/2026-07-15-lab-summary-challenges-and-approach.md` (lines 20–53), `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md` (gap 21 at lines 376–379; 4.M3 at lines 492–494), `docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md` (§1 plate table, lines 21–28), `configs/config.yaml:52-75` (preprocess chain and `crop_range`), `src/raman/analysis/group_stats.py` (`permutation_test:146`, `equivalence_test:224`, `fdr_sig:40`, `ci_lo/ci_hi:60-61`, decision rule `:292`), and `RESEARCH_NOTEBOOK.md:2205-2278`.
Before the slide is shown the presenter must supply four values, each drawn until then as the literal string `[PLACEHOLDER — presenter to supply]`: cells per arm (stained and unstained), the bootstrap count `n_boot` for the screen, the numeric Δ in L2 units, and any verdict counts. Note for the scale-conscious: the notebook records that a Cohen's-d = 0.2 margin is ≈ 0.001 in raw L2-residual units *on the nuclear-vs-cytoplasm data* (`RESEARCH_NOTEBOOK.md:2252`) — that is a scale reference from a different comparison and must **not** be printed as this screen's Δ. Two housekeeping flags: the source index numbers this card **Experiment 7**, so reconcile the card number with the deck's Experiment running order; and the locator caption's stage number must be copied from F19's final S1–S18 rail.

**Prompt for a graphics AI**

Draw a flat vector 13.333 × 7.5 in slide, white `#FFFFFF`, Inter, no shadows, no 3D, no icons. Title top-left 28 pt: "Experiment 6 — The stain-artifact screen: proving the model did not just learn the dye"; `F17` and `EXPERIMENT` top-right in `#5B6572`. Top row: three equal `#F5F7FA` panels with 1 px `#C7CDD6` borders, headed QUESTION, DESIGN, MEASUREMENT. DESIGN holds two columns of four small circles — left four empty with `#5B6572` dashed outlines labelled A1 B1 C1 D1, right four filled `#2E74D9` at 35 % tint labelled A3 B3 C3 D3, joined by four ↔ bars, caption "matched: same dose · same day · same batch". Middle: one full-width hero panel. X axis "Raman shift (cm⁻¹)" from 370 to 3100, ticks 500/1000/1500/2000/2500/3000. Y axis "Stained − unstained mean difference (L2-normalised, unitless)" with only three ticks: +Δ, 0, −Δ. A pale `#E1D8EC` horizontal band centred on zero with dashed edges labelled +Δ and −Δ; a dashed `#5B6572` line with a grey `#BFC6CF` confidence ribbon weaving in and out of it, marked "SCHEMATIC — NOT MEASURED". Beneath the axis, a segmented ribbon: `#E1D8EC` = CERTIFIED CLEAN, solid `#6A3D9A` = ARTIFACT CONFIRMED, `#6A3D9A` with −45° pale hatch = NEGLIGIBLE, near-white with a dotted `#98A1AC` outline = UNDERPOWERED — each labelled in words. Bottom-left strip: the decision rule plus "SPECIFIED, NOT BUILT". Takeaway bar at the bottom with a 3 px `#6A3D9A` left rule.

---

> **REVISION: MERGE→F101** — One fired pre-registered gate, one figure. F18 is the same rank-biserial -0.892 result told as an experiment card.

### F18 — Experiment 7 — The band-score axes that failed their own pre-registered positive control

**Section:** Experiment · **Priority:** deep · **Type:** experiment card with a three-class paired-Δ chart, the predicted direction drawn as a ghost arrow, and a revised-diagnosis footer

**Why this figure exists**

Every gate in this program is asserted to be real; this is the one slide that proves it, because here a gate actually killed a finished feature. The band-score axes (protein-/lipid-/nucleic-acid-associated projections of each cell's spectrum) were fully built — 8 tasks, Explore axes, brightfield heatmap, CSV export and an Ask template, "17 commits, 1828 tests green" as recorded in `RESEARCH_NOTEBOOK.md` — and then failed the biological positive control that spec §6 had pre-registered before any of it was written. Without this figure the audience has to take on faith that pre-registration in this project is more than a word, and the more interesting half of the story never gets told: the follow-up audit found no coordinate-frame bug and no labelling defect, so the honest conclusion is that the *control* was mis-specified, not the code. It also stops a listener from over-reading the one result that did survive — the L2-closure-immune lipid ÷ protein ratio moved for real, and that has to sit next to the failure so nobody quotes it as a rescue.

**The one takeaway**

*The pre-registered gate killed a fully built feature — and the audit found a mis-specified control, not broken code: nucleic-acid-associated bands also report cytoplasmic ribosomal RNA.*

**What it must show**

All values verified in `RESEARCH_NOTEBOOK.md` (2026-07-19 entries, lines ~1178–1381) and `docs/superpowers/specs/2026-07-19-band-score-axes-design.md` unless flagged.

- **The pre-registered gate, quoted as a condition, not a result** — spec §6: "the nucleic-acid score should be higher in nuclear points… **This is the gate on whether the feature is meaningful — if it fails, the axes ship disabled or not at all rather than shipping a labelled artefact.**"
- **Design** — paired within-cell nuclear vs cytoplasmic per-point band scores; **259 paired cells** (1,785 cells excluded as single-region), **400 nuclear points** vs **4,839 cytoplasm points**, out of a session of **2,044 cells**; `group_stats.paired_permutation_test(n_perm=10000, alpha=0.05, seed=0)`; bootstrap 95 % CI, n_boot = 2000; run headlessly through the GUI capture harness on a real session.
- **The three measured paired Δ values (nuclear − cytoplasm), in L2-normalised score units:**
  - protein-associated **+0.001449** [+0.00119, +0.00172], rank-biserial **+0.647** — **fails max-statistic FWER** (max-null threshold **0.001643**); FDR-only, must be quoted as weak
  - lipid-associated **+0.009486** [+0.00828, +0.01065], rank-biserial **+0.877** — FWER-significant
  - nucleic-acid-associated **−0.005435** [−0.00610, −0.00473], rank-biserial **−0.892** — FWER-significant, and the **opposite sign to the prediction**
- **The ghost arrow**: the pre-registered direction was Δ > 0 for nucleic acid. Drawn as a falsified path, not as data.
- **Magnitude in words, not just L2 units** — |Δ| ≈ 18 % of the median nucleic-acid point score (median 0.0303, IQR 0.0088); rank-biserial −0.89 means nearly every paired cell moves the same (wrong) way.
- **One p-statement, once**: all three raw p-values sit at the permutation resolution floor — `p < 1e-4`, bounded by 10,000 sign-flips (flagged per class in the JSON as `p_at_permutation_floor`).
- **The closure-immune companion that survived**: Δ(lipid ÷ protein ratio) = **+0.504** [+0.397, +0.611], rank-biserial **+0.606**, FWER-significant, **258 paired cells**. Provably invariant to the L2 scale factor (decision D6) — a real norm-invariant compositional shift that does **not** rescue the nucleic-acid axis.
- **Audit result (clean)** — no coordinate-frame bug, no gross labelling defect: **7.6 %** of points labelled nuclear against an **8.7 %** nuclear area fraction (median nucleus 365 px vs median cell 4,192 px); `labels.npz` and `nucleus_mask.npz` both 13,294 × 14,375; this session's `overview_factor` unset (= 1).
- **Revised diagnosis** — "nucleic-acid-associated" bands (**785, 1094, 1578 cm⁻¹**, verified centres in `src/raman/analysis/chem_priors/band_assignments.json`; the class has 8 class-specific rows: 668, 728, 785, 811, 1094, 1372, 1480, 1578 cm⁻¹ — 811 cm⁻¹, the RNA A-form backbone row, was added in the 2026-07-21 curation pass and only sharpens the diagnosis) report **RNA as well as DNA**, and cytoplasm is dense with ribosomal RNA. A defensible control needs a **DNA-selective contrast**, not nucleic-acid-associated bands.
- **What was kept** — the spec and plan carry a SHELVED banner; the UI branch `feat/band-score-axes` is unmerged; the pure projection module `band_scores.py` (+ 14 tests) **was** retained on `main` (commit `c02d2b7`), along with the D1 finding: specific-only per-cell protein↔lipid r = **−0.2493** vs all-bands r = **+0.9275**, kernel cosine overlap **0.1089** (the value recorded at the time was 0.251; the kernel became bin-integrated/unit-mass and the cosine closed-form on 2026-07-21/22, and 0.1089 is the current, exact, grid-independent number — print 0.1089, never 0.251).
- **FLAG — experiment numbering.** The underlying notebook card is titled "Experiment 6"; this brief's title says "Experiment 7", which collides with the stain-artifact screen. Presenter to confirm the deck's experiment number: **[PLACEHOLDER — presenter to supply]**.
- **FLAG — not reproducible from this clone.** `out/gate/band_scores_diagnostic.json` is not present (`out/gate/` is empty) and the `band_scores` gui_capture scenario is not on `main`; the branch `feat/band-score-axes` does not exist in this checkout. The numbers above are preserved only in `RESEARCH_NOTEBOOK.md`.

**Layout**

BODY is a **3 + 9 column split**, upper band + footer strip. Reading order: left spine top-to-bottom → **A** → **B** → footer.

*Left text spine (cols 1–3, 2.68 in wide, y 1.30 → 4.75 in, no panel box, no letter).* Three stacked fields, each a HEAD-caps kicker in `INK-2` over 2–3 lines of LABEL text in `INK`, separated by 1 px `RULE` hairlines:
1. `QUESTION` — does a nucleic-acid band score actually read as nuclear inside a real cell?
2. `DESIGN` — paired within-cell, nuclear vs cytoplasmic per-point scores; 259 paired cells; 10,000-permutation paired test, significance under dependence (max-stat FWER primary).
3. `PRE-REGISTERED GATE` — set in spec §6 *before* the build: nucleic acid must be **higher** in nuclear points, or the axes do not ship.

*Panel A (cols 4–9, 6.02 in wide × 3.45 in tall, y 1.30 → 4.75).* Horizontal dot-and-interval chart, three rows, `PANEL` fill, 1 px `RULE` border, spines bottom only.
- x = `Paired Δ score, nuclear − cytoplasm (L2-normalised intensity, unitless)`, range **−0.008 → +0.012**, ticks **−0.005 / 0 / +0.005 / +0.010**. Zero drawn as a 1.5 px `INK` vertical reference line, tick explicitly labelled `0`.
- Rows top→bottom at 0.62 in pitch, each labelled in place at LABEL weight on the left inside the panel: `protein-associated`, `lipid-associated`, `nucleic-acid-associated`.
- Marker: 0.14 in disk at the Δ, 2 px horizontal CI whisker with 0.08 in end caps. Filled = FWER-significant; open ring = not.
- Right-aligned ANNOTATION mini-column at the panel's inner right edge, header `Rank-biserial (unitless)`: `+0.647` / `+0.877` / `−0.892`.
- **Ghost arrow**, on the nucleic-acid row only, offset 0.14 in **above** the row centre: a 2 px dashed arrow from x = 0 rightward to x ≈ +0.006, open 30° V-head, with a `✕` at its midpoint.
- One ANNOTATION footnote line inside the panel, bottom-left, two lines: n and the p-floor statement.

*Panel B (cols 10–12, 2.90 in wide × 3.45 in tall, same y band).* Single-row dot-and-interval chart on its own axis — the units differ, so it must never share A's axis.
- HEAD-caps panel kicker above the axes: `CLOSURE-IMMUNE COMPANION`.
- x = `Paired Δ, lipid ÷ protein score ratio (unitless)`, range **0 → +0.7**, ticks **0 / 0.25 / 0.50**. Zero line 1.5 px `INK`.
- One filled 0.14 in disk at **+0.504** with CI whisker [+0.397, +0.611].
- Two ANNOTATION lines beneath.

*Footer strip (full 12.23 in width, y 5.00 → 5.98 in).* `PANEL` fill, 1 px `RULE` top border, three fields separated by vertical 1 px `RULE` hairlines at roughly 30 % / 30 % / 40 % of the width, each with an ANNOTATION-caps kicker in `INK-2` over LABEL text:
1. `VERDICT` — problem badge + text.
2. `AUDIT` — a filled teal chip + text.
3. `REVISED DIAGNOSIS` — two lines of LABEL text, the payload of the slide.
A single ANNOTATION provenance line runs along the footer's bottom edge in `INK-2`.

*Locator inset* 2.60 × 0.52 in, bottom-right, y 6.03 → 6.55. *TAKEAWAY strip* full width from y 6.65, 3 px left rule in `PROBLEM`.

No gridlines. No legend — every marker state is labelled in place.

**Color & style application**

- `SIG` `#6A3D9A` **filled** disk + `SIG` CI whisker — passes the max-statistic FWER (lipid, nucleic acid, and the ratio in B). `NS` `#BFC6CF` fill with a 1 px `NEUTRAL-3` `#98A1AC` stroke, **open ring** — protein, which fails FWER and survives FDR only. Fill state, not hue, carries the distinction.
- `PROBLEM` `#C0392B` — three uses only: the ghost prediction arrow (2 px dashed `4,3`, `✕` at midpoint, the struck-out-path motif from §6.7), the problem badge in the footer, and the word `FAILED`. No green appears anywhere in this figure, so the green/crimson deuteranopia pair cannot arise.
- `FIX` `#0F766E` — one use only: the filled rounded audit chip carrying a white `✓` and its word, per §2.5. No teal area fill anywhere else.
- `NUCLEUS` `#00A6C0` — the word "nuclear" only, inside the Panel A axis title and the row-label key; cytoplasm is `INK-2` `#5B6572`. No cyan mask fill in this figure, so `FIX` and `NUCLEUS` never collide as unlabelled areas.
- Structure: `PAPER` `#FFFFFF`, `PANEL` `#F5F7FA` fill, `RULE` `#C7CDD6` hairlines and panel borders, `INK` `#1F2937` for type, axes and the zero reference line, `INK-2` for ticks, units, annotation and the provenance line.
- Motifs reused: the problem badge (§6.8), the FIX chip (§2.5), the struck-out/forbidden path (§6.7), the locator inset (§5). No cell glyph, no nucleus glyph, no laser spot, no spectrum sparkline, no swimlane.
- Type: Inter throughout; `band_scores.py`, `band_assignments.json` and `p_at_permutation_floor` in JetBrains Mono at their surrounding step. Dark variant swaps base + semantic tokens to the §2.1–2.5 dark column; hues, dashes, fill states and layout unchanged.

**Annotations & callouts**

- Title: `Experiment 7 — The band-score axes that failed their own pre-registered positive control`
- Section tag: `EXPERIMENT` · Figure ID: `F18`
- Spine kickers / text: `QUESTION` — `Does a nucleic-acid band score read as nuclear inside a real cell?` · `DESIGN` — `Paired within-cell, nuclear vs cytoplasmic per-point scores. 259 paired cells. Permutation paired test, n_perm = 10,000, seed 0. Significance under dependence: max-statistic FWER primary.` · `PRE-REGISTERED GATE` — `Set in spec §6 before the build: the nucleic-acid score must be HIGHER in nuclear points — or the axes ship disabled, or not at all.`
- Panel A axis title: `Paired Δ score, nuclear − cytoplasm (L2-normalised intensity, unitless)`
- Panel A row labels: `protein-associated` · `lipid-associated` · `nucleic-acid-associated`
- Panel A in-place value labels (ANNOTATION, beside each marker): `+0.001449 [+0.00119, +0.00172] — FDR only, quote as weak` · `+0.009486 [+0.00828, +0.01065]` · `−0.005435 [−0.00610, −0.00473] — |Δ| ≈ 18 % of the median nucleic-acid point score`
- Panel A right mini-column header: `Rank-biserial (unitless)`
- Ghost arrow label (above): `Pre-registered prediction: nuclear > cytoplasm (Δ > 0)` · at the `✕` (ANNOTATION, `PROBLEM`): `falsified — measured Δ is negative`
- Panel A footnote: `n = 259 paired cells (1,785 excluded, single-region) · 400 nuclear vs 4,839 cytoplasm points · session n = 2,044 cells` / `All three raw p at the permutation floor: p < 1e-4, bounded by 10,000 sign-flips`
- Panel B kicker: `CLOSURE-IMMUNE COMPANION` · axis title: `Paired Δ, lipid ÷ protein score ratio (unitless)` · value label: `+0.504 [+0.397, +0.611]` · notes: `Rank-biserial +0.606 · FWER-significant · n = 258 paired cells` / `Provably invariant to the L2 scale factor (D6) — real, but it does not rescue the nucleic-acid axis`
- Footer 1 — badge `!` + `VERDICT`: `Gate FAILED — do not ship the axes as validated. Spec and plan carry a SHELVED banner; the UI branch is unmerged.`
- Footer 2 — chip `✓ MASK AUDIT CLEAN` + `AUDIT`: `No coordinate-frame bug, no gross labelling defect. 7.6 % of points nuclear against an 8.7 % nuclear area fraction — exactly what the mask geometry predicts.`
- Footer 3 — `REVISED DIAGNOSIS`: `The control was mis-specified, not the code. "Nucleic-acid-associated" bands (785 · 1094 · 1578 cm⁻¹) report RNA as well as DNA, and cytoplasm is dense with ribosomal RNA — so a negative Δ is a plausible biological result. A defensible control needs a DNA-selective contrast.`
- Footer provenance line: `Kept on main: the pure band_scores.py projection + 14 tests, and D1 — specific-only protein↔lipid r = −0.2493 vs all-bands r = +0.9275, kernel cosine overlap 0.1089.`
- Locator caption: `S## · MODEL` — exact stage number `[PLACEHOLDER — presenter to supply]` from the F19 master rail.
- Takeaway: `The pre-registered gate killed a fully built feature — and the audit found a mis-specified control, not broken code: nucleic-acid-associated bands also report cytoplasmic ribosomal RNA.`

**Deliberately omitted**

- The 41-row band-assignment table and its 13-entry source registry — only the three nucleic-acid centres the diagnosis turns on are named.
- The mask-audit micrograph (`docs/audit/2026-07-19-nucleus-mask-audit.png`) — its verdict is one footer line; the image is a backup slide.
- Candidate explanations (a)–(c) from the notebook (band selectivity, re-registration, acquisition confounds) — only the surviving diagnosis and the closure companion earn space.
- The two residual mask-quality issues (8,366 connected components for ~6,400 cells; 46.5 % of nuclear pixels outside any cell) — real, but neither is large enough to explain a −0.89 effect, so they are speaker notes.
- Asterisk significance ladders and exact p-values — the p-floor statement plus the FWER/FDR verdict is the honest encoding.

**Data / assets needed**

- **All numbers: `RESEARCH_NOTEBOOK.md`, 2026-07-19 entries, lines ~1178–1381** (gate-failure table at ~1271–1275; ratio at ~1307–1314; correction and audit at ~1316–1356).
- Gate wording: `docs/superpowers/specs/2026-07-19-band-score-axes-design.md` §6 (and the SHELVED banner, lines 3–10); D1/D6 in §2.
- Band centres and class membership: `src/raman/analysis/chem_priors/band_assignments.json`; class-specific selection via `src/raman/analysis/chem_priors/band_scores.py` (`specific_bands`, `score_matrix`, `lipid_protein_ratio`).
- Optional backup slide: `docs/audit/2026-07-19-nucleus-mask-audit.png` (present, 577 KB).
- **Presenter must supply:** the deck's experiment number (the notebook card is "Experiment 6"), the F19 locator stage number, and — if anyone asks to see the artefact — a re-run of `out/gate/band_scores_diagnostic.json`, which is **absent from this checkout** and requires the `band_scores` capture scenario from the parked `feat/band-score-axes` branch, which is also not present. Session bundle `Save_Session_21_Date_7_7_26.zip` is not in git.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in light slide, Inter type, white `#FFFFFF` ground, no shadows or 3D. Top-left title "Experiment 7 — The band-score axes that failed their own pre-registered positive control", right-aligned tag "EXPERIMENT" with "F18" above it in `#5B6572`. Body splits 3 + 9 columns. Left third: three stacked text fields "QUESTION", "DESIGN", "PRE-REGISTERED GATE", separated by 1 px `#C7CDD6` hairlines. Centre panel (`#F5F7FA` fill, 1 px `#C7CDD6` border): a horizontal dot-and-CI chart, x axis "Paired Δ score, nuclear − cytoplasm (L2-normalised intensity, unitless)" from −0.008 to +0.012, ticks −0.005/0/+0.005/+0.010, a `#1F2937` vertical zero line. Three rows: "protein-associated" as an open grey ring at +0.001449; "lipid-associated" as a filled `#6A3D9A` disk at +0.009486; "nucleic-acid-associated" as a filled `#6A3D9A` disk at −0.005435, each with a horizontal CI whisker. Above the bottom row draw a dashed `#C0392B` arrow pointing right from zero with an "✕" at its midpoint, labelled "Pre-registered prediction: nuclear > cytoplasm (Δ > 0)" and "falsified". Right panel: one filled `#6A3D9A` disk at +0.504 on a separate axis "Paired Δ, lipid ÷ protein score ratio (unitless)", 0 to 0.7. Below both, a full-width footer band with a crimson `#C0392B` "!" badge reading "Gate FAILED", a teal `#0F766E` chip with a white "✓" reading "MASK AUDIT CLEAN", and a "REVISED DIAGNOSIS" text block. Bottom takeaway strip with a 3 px `#C0392B` left rule.

---

> **COMPLEXITY FIX** — New figure, but a nine-stage attrition rail plus a designed-vs-executed masthead plus a model-matrix ledger is three objects, and will inherit the failure it was commissioned to fix.
>
> *Fix:* Stage version = the survivor rail only, five labelled drops ending at 2,044 cells / 5,239 point spectra, with the absent spectral-QC gate drawn as an open hole. The masthead reduces to one strap line; the model-matrix ledger moves to G09's honesty panel where the numbers it qualifies appear.

### G01 — What the dataset actually is: one prep, one coverslip, one stain — and every cell that fell out on the way

**Section:** Experiment (adjacent to F10/F22) · **Priority:** core · **Type:** CONSORT-style attrition rail — a designed-vs-executed masthead above a nine-stage vertical survivor/drop rail, terminating in a model-matrix ledger

**Why this figure exists**

F10 shows a 24-well plate with four doses × two harvest days × three stain arms and F22 promises that "every stage reports a counted drop", but nowhere in the deck does a single number appear. That is the one omission a methods reviewer will not forgive: no statistic in the Statistics or ML sections — not the ρ ≈ 0.42, not the AUC ≈ 0.69, not the +0.311 within-cell locality delta, not the −0.89 rank-biserial of the failed nucleic-acid gate — is judgeable without N and its provenance. Worse, the deck currently invites a specific false inference: an audience that sees a fully populated 24-well plate map in F10 and then sees results will assume the plate was executed. It was not. `docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md` is a design dated 2026-06-29 with unfilled `[FILL IN]` fields and **no result anywhere in `RESEARCH_NOTEBOOK.md`**, while every quantitative result in the deck comes from **one saved session** — `Save_Session_21_Date_7_7_26.zip`, well `HDF7_2D_26`, one coverslip, one stain channel, one biological prep (`batch_id` is uniformly `"batch0"`, which the notebook records as "the *correct* single-batch state for the current single-prep dataset"). This figure states that out loud, once, with the real chain of counts, so that the caveats attached to every later result are already in the room before those results appear. It is also where the deck's most honest engineering claim gets its evidence: cells leave this dataset at named, counted choke-points, and the one place a spectrum could have been dropped and never is (there is no spectral-QC gate) is drawn as an open hole rather than quietly left out.

**The one takeaway**

*Every number in this deck rests on one prep, one coverslip and one stain: 6,422 segmented cells narrow to 2,044 cells and 5,239 point spectra, and the 24-well plate is a design, not a result.*

**What it must show**

All counts below were read out of the repository; each is tagged with where it came from. Anything not found is written literally as `[PLACEHOLDER — presenter to supply]`.

*Masthead — designed vs executed*

- **Designed** (F10's plate): 1 plate · 24 wells · 24 coverslips · 4 H₂O₂ doses × 2 harvest days × 3 stain arms · no within-plate replicate (`docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md`, §1; well keyspace `PLATE_ROWS = "ABCD"`, `PLATE_COLS = range(1, 7)` in `src/raman/session/experiment.py:12-13`). **Executed: no result for this plate exists in `RESEARCH_NOTEBOOK.md`** (grep-verified). Status chip = `DESIGN — NOT YET EXECUTED`.
- **Executed** (everything the deck actually measures): **1 well `HDF7_2D_26`**, 1 coverslip, **1 biological prep**, **1 stain channel** (`Live/Dead`, Thermo Fixable Blue, UV-excited ~350 ex / ~450 em), **1 laser line** (532 nm), **20 planned focal bands of which 6 were collected**.
  - Single-prep evidence: `batch_id` is derived at the ingest choke-point from each cell's `acq_date` (`src/raman/analysis/batch_grouping.py`), the running app passes no `sessions=`, so "production `batch_id` is uniformly `batch0` — which is the *correct* single-batch state for the current single-prep dataset" (notebook, 2026-07-20, Phase-0 foundations). The same entry states plainly that this placeholder is **not** yet an honest leave-one-batch-out unit.
  - Single-stain evidence: the notebook records "the current single-stain (Live/Dead) workflow"; `experiments/livedead_ml_experiment.py:60` hard-sets `FL_CHANNEL = "Live/Dead"` and reads a single threshold from `fl_gates.json`.
- **A second, earlier acquisition exists and is a different thing**: the Huh7 pilot **area scan** of 2026-05-26 (`data/processed/huh7_singlecell_5_26_26/cells_log.yaml`): 520 DAPI markers → **476 cells after filtering** → Raman-map coverage classes **366 outside / 91 full / 19 partial**, median **15.5 Raman pixels per cell**. It is an area map, not the point-targeted workflow, and **no result in the deck is computed from it** — it must appear as a clearly separated side lane so nobody adds 476 to 2,044.
- Total independent biological preps behind the deck's results: **1**. Whether any further prep exists off-repo: `[PLACEHOLDER — presenter to supply]`.
- Stains realised: **1 of the many the platform claims**. The unrealised stain slots are drawn, empty, because the platform claim is precisely that this number should grow.

*The rail — nine stages, real counts*

1. **Coverslip imaged** → **1** brightfield mosaic, single pre-stitched `.tiff`, **13294 × 14375 px** at **0.363 µm/px** (both from the 2026-07-14 per-point-FL entry and the nucleus audit; `labels.npz` and `nucleus_mask.npz` share that grid).
2. **Segmented cell labels** → **6,422 cells** (notebook 2026-07-16, GUI golden run on `Save_Session_21`: "6422 cells, 40 landmarks"). The nucleus audit independently describes "~6400 cells".
3. **Planner drop stages 1–4** (one row, four counters) → **5,277 cells in scope** (notebook 2026-07-14 export-preview timing: "5277 in-hull cells × 5 pts/cell", `n_cells_exported` = 5277). **Derived drop: 1,145 cells (6,422 − 5,277).** The four counters that split that 1,145 are `n_excluded_manual`, `n_dropped_outside_hull`, `n_gate_excluded`, and the per-group cap in `groups{}` — all defined in `PlanSummary` (`src/raman/targeting/targeting_export.py:44-59`, canonical order at `:15-23`). **The per-counter split is `[PLACEHOLDER — presenter to supply]` and is readable verbatim from the `counts` block of the export's `{base}.manifest.json` sidecar.** Do not guess it on the slide.
4. **Exported target points** → **23,468 planned spectra** (notebook 2026-07-14 and independently confirmed unchanged in the 2026-07-16 focus-surface entry: "the total exported point count (23468) are unchanged"). Note the honest arithmetic: 5,277 cells at a **cap** of 5 points/cell would be 26,385; the cap is a maximum, not a guarantee — `_sample_points_for_cell` → `cell_sampling.points_for_outline` returns fewer points for small or thin outlines — so the realised mean is ≈4.45 points/cell.
5. **Focal bands planned → collected** → **20 planned band Z values, 6 collected** (2026-07-16 entry counts 20 exported band Z values; 2026-07-19 reconstruction entry recovers six collected bands).
6. **Cells actually acquired** → **2,051 cells**, reconstructed band-for-band from the incremental save series as **323 / 283 / 361 / 345 / 385 / 354** (sums exactly to 2,051; `tools/repair_legacy_focal_bands.py`, notebook 2026-07-19, and independently corroborated against a 2026-07-05 screenshot). **Derived drop: 3,226 targeted cells never measured (5,277 − 2,051)** — collection stopped after six of twenty bands. On the point axis: **23,468 planned → 5,239 retained**, a derived shortfall of **18,229 planned point spectra never acquired**.
7. **Spectral QC gate** → **this stage does not exist.** `docs/planning/EXTERNAL_REVIEW_2026-07-13.md`, finding **S1** (verified "high"): "No spectral QC gate. The only per-spectrum handling is despiking — no detector-saturation, SNR, or off-cell/blank rejection anywhere." Zero spectra have ever been rejected for quality. Draw it as a gate diamond with an **OPEN** badge and the count `0 spectra rejected (n points)`, not as a silent omission.
8. **Analysis ingest choke-point** → **2,044 cells · 5,239 point spectra** (`experiments/pointfl_colocalization_experiment.py` header and the 2026-07-14 entry: "a real 1.6 GB session (2044 cells, 5239 measured points)", 2.56 points/cell). **Derived drop: 7 cells (2,051 − 2,044).** The two mechanisms that can produce it are both counted by the ingest and both named in the code: `n_unmatched` (measured ids absent from `labels.npz` — the 2026-07-19 entry documents "six pre-existing orphan cells" of exactly this kind) and `n_excluded` (`src/raman/analysis/analysis_ingest.py:96-101, 144`, where `keep = in_present & ~is_excluded` makes exclusion the single choke-point so "an excluded cell never reaches any viewer/statistic", `:52-53`). **Exact split = `[PLACEHOLDER — presenter to supply]`, readable from the ingest's returned `n_unmatched` / `n_excluded`, with the per-cell audit trail in the session's bundled `exclusions_log.csv`.**
9. **Model matrix** → cells that have **both** a per-cell mean spectrum **and** a finite `Live/Dead` readout (`build_dataset` in `experiments/livedead_ml_experiment.py`: `keep = [c in fl_by_id for c in cell_ids]`). **N = `[PLACEHOLDER — presenter to supply]` cells × 668 wavenumbers.** The 668 is verified: 1,024 native detector channels cropped to `[370.0, 3100.0] cm⁻¹` (`configs/config.yaml:59-60`). Class balance is **~7 % positive** above the gate threshold (`experiments/livedead_ml_experiment.py:15`; corroborated in `docs/planning/EXTERNAL_REVIEW_2026-07-13.md:126`, "continuous target primary (7% positives)").
9b. **The within-cell paired subset** (a second, much smaller terminal N the deck also quotes) → **259 paired cells; 1,785 cells dropped as single-region; 400 nuclear vs 4,839 cytoplasm points** (notebook 2026-07-19 band-score gate entry). Both identities check exactly: 259 + 1,785 = 2,044 and 400 + 4,839 = 5,239. Show that arithmetic closing — it is the proof the rail is a real accounting and not a decoration.

*Two provenance caveats that must be visible on the slide, not in the notes*

- The counts on rows 2–4 come from **different reads of the same saved well at different dates**; an earlier 2026-07-05 entry reports **5,285** segmented cells and the coverage golden reports **"Segmented, not targeted: 5267"** (= 5,277 with its ten fixture cells). The figure describes **the 2026-07-07 save `Save_Session_21_Date_7_7_26.zip`**; say so on the canvas in the provenance line rather than silently picking one number.
- Nuclear/cytoplasm point labels are **reconstructed, not stored** (external review finding **S2**, "CONFIRMED, reproduced": `reconstruct_point_positions` infers the sampler's N and can mislabel when acquisition dropped a point). Row 9b therefore carries a one-line reliability caveat.

**Layout**

13.333 × 7.5 in. Title band 0.45–1.20 in, body 1.30–6.55 in, takeaway from 6.65 in. Reading order A → B → C → D, strictly top-to-bottom then left-to-right.

- **Panel A — designed vs executed masthead.** Full live width (x 0.55 → 12.78 in), y 1.30 → 2.16 in. No panel border; a single 1 px `RULE` hairline beneath it. Two rows of chips, each row prefixed by a LABEL-caps word at the left margin.
  - Row 1, `DESIGNED`: a 0.62 × 0.44 in miniature 4 × 6 plate glyph (the F10 plate reduced to a bordered rectangle of 24 tiny circles with the A1 corner clipped), then four count chips — `1 plate` · `24 coverslips` · `4 doses × 2 days × 3 stains` · `0 replicates within plate` — then, right-aligned, the status chip `DESIGN — NOT YET EXECUTED`.
  - Row 2, `EXECUTED`: a 0.34 in coverslip token (square, 1.5 px `BF` stroke, one corner clipped), then five count chips — `1 well HDF7_2D_26` · `1 biological prep (batch0)` · `1 stain channel: Live/Dead` · `1 laser line: 532 nm` · `6 of 20 focal bands collected`.
  - Between the two rows, at x ≈ 9.6 in, a small vertical-hatched block spanning both rows labelled `the gap this figure exists to close`. Nothing else occupies that column.
- **Panel B — the attrition rail.** Columns 1–8 (x 0.55 → 8.65 in), y 2.42 → 6.10 in. `PANEL` fill, 1 px `RULE` border, 0.18 in inner padding. Nine stage rows at 0.38 in pitch.
  - Each row, left to right: the stage numeral in LABEL 500; a **survivor bar** whose left edge is fixed at x 1.55 in and whose width is proportional to the surviving count on a **linear** scale (the largest, 6,422, spans 4.60 in); immediately right of it the **drop stub**, hatched, whose width is the count lost at that stage on the same scale; then the stage name in LABEL and its module/function in ANNOTATION mono beneath; then, right-aligned at x 8.47 in, the surviving count in LABEL 500 with its unit — `6,422 (n cells)`, `5,239 (n points)`.
  - Because the point axis (23,468 → 5,239) and the cell axis (6,422 → 2,044) are different units, they must not share one bar. Rows 1–3, 6, 8, 9 are **cell** bars; rows 4 and 5 are drawn as a **separate, indented sub-rail** in the same panel, offset 0.30 in right, with its own `n points` unit label and its own scale note `points axis — separate scale`. One 1 px `RULE` bracket ties the two sub-rails to row 6.
  - Row 7 (spectral QC) is not a bar at all: a 0.55 in `GATE` diamond sitting in the bar channel, empty, with a full-width dotted `RULE` line running through it and the words `no such stage exists`.
  - Beneath row 9, a 0.24 in **arithmetic-closure strip**: `259 + 1,785 = 2,044 cells` and `400 + 4,839 = 5,239 points`, in ANNOTATION mono.
- **Panel C — terminal ledger.** Columns 9–12 (x 8.95 → 12.78 in), y 2.42 → 4.60 in. `PANEL` fill, 1 px `RULE` border. Three stacked blocks separated by 1 px `RULE` rules:
  1. `Model matrix` — `[PLACEHOLDER — presenter to supply] cells × 668 wavenumbers`, `2.56 points per cell`, `~7 % positive above the gate`, `1 stain · 1 prep · 1 well`.
  2. `Within-cell paired subset` — `259 cells · 400 nuclear points · 4,839 cytoplasm points`, plus the S2 reliability caveat line.
  3. The mandatory uncertainty chip: `n = 2,044 cells · 5,239 points · single batch · single prep`.
- **Panel D — the side lane.** Columns 9–12, y 4.86 → 6.10 in. `PANEL` fill, 1 px `RULE` **dashed** border to mark it as *not part of the rail*. Heading `A separate, earlier acquisition — not in any result above`. Four ANNOTATION rows: `Huh7 pilot area scan, 2026-05-26` · `520 DAPI markers → 476 cells after filtering` · `Raman coverage: 366 outside · 91 full · 19 partial` · `median 15.5 Raman pixels per cell`. One `PROBLEM`-coloured ANNOTATION line: `do not add these to the counts on the left`.
- **Provenance line**, ANNOTATION `INK-2`, x 0.55 in, y 6.22 in, single line, spanning under Panel B.
- **Locator inset**, 2.60 × 0.52 in, right edge on the right margin, bottom edge 0.10 in above the takeaway strip (it overlaps nothing — Panel D stops at 6.10 in). All 18 segments filled `SOFTWARE` with a 1 px `INK` outline around the whole run; caption `S01–S18 · BENCH → MODEL`. *(If F19 numbers its stages differently, use F19's numbers; the span "the entire workflow" is the binding part.)*
- **Takeaway strip** from y 6.65 in, height 0.45 in, 3 px left rule, sentence in HEAD 600 `INK`.

Primary graphical objects per panel: A = 3 groups (plate glyph, coverslip token, chip rows); B = 9 rows + 1 gate; C = 3 blocks; D = 1 block. Within budget.

**Color & style application**

- **Survivor bars**: `NEUTRAL-2` `#BFC6CF`, flat fill, no border. Deliberately hueless — the survival chain must read in pure greyscale from 3 m.
- **Drop stubs**: `EXCLUDED` — `#98A1AC` with **45° hatch** and a small `✕` at the stub's centre. This is the reserved dropped-row encoding and it is the only encoding used for a loss anywhere on the canvas. Every stub carries its own count and reason in ANNOTATION beneath the row, so hatch never carries meaning alone.
- **Designed-but-not-executed** (the plate glyph, the status chip, the "gap" block, the unrealised stain slots): **vertical hatch** on `NEUTRAL-3` `#98A1AC` — the system's fixed hatch angle for *planned / not built*. Never `PROBLEM` red: an unexecuted design is not a defect.
- **Stain chips**: the realised stain is a fluorescence-tile motif — 0.30 in square, `FL1` `#2E74D9` at 35 % tint, 1 px `#2E74D9` border, direct label `Live/Dead (Fixable Blue)`. The unrealised slots beside it are the **same square, vertical-hatched `NEUTRAL-3`, no hue**, labelled `further stains — none acquired yet`. `FL2` magenta is **not** used here: no second stain exists in this dataset and drawing one in its reserved colour would assert a readout that was never measured.
- **Module / choke-point accents**: the planner row and the ingest row each carry a 4 px `SOFTWARE` `#46618C` left accent bar (architecture layer-block motif, pure Qt-free code), with the module basename in JetBrains Mono beneath the stage name. No BUILD-STATUS stripe is needed — these stages are built and running.
- **The missing QC gate**: `GATE` diamond, `INK` outline, `PANEL` fill; beside it an **OPEN** badge — the problem-badge geometry (0.26 in rounded square) with `PANEL` fill and a 1.5 px `PROBLEM` `#C0392B` outline containing a `!` — and one ANNOTATION line in `PROBLEM`: `0 spectra rejected — no saturation / SNR / off-cell gate exists (external review S1)`. This is the only `PROBLEM` red on the canvas apart from Panel D's one-line warning.
- **Laser / Raman**: `RAMAN-532` `#17A81A` appears exactly once — as the small filled disk on the `532 nm` chip in Panel A, annotated `not to scale`. It never touches a bar, a count, or an axis.
- **Cell / nucleus glyphs**: row 9b's label may carry one cell glyph (2 px `CELL-EDGE` `#E8B10A` outline, `BF` `#E9EBEE` fill) containing one nucleus ellipse (1.5 px `NUCLEUS` `#00A6C0`, 18 % tint fill) at 0.28 in wide, `not to scale`. Nothing else on the canvas uses amber or cyan.
- **Type**: `INK` `#1F2937` for the title, stage names, surviving counts, the takeaway. `INK-2` `#5B6572` for module paths, counter names, units, drop reasons, the provenance line and every `[PLACEHOLDER — presenter to supply]`. Counters, module names, file names, config keys and the well id in **JetBrains Mono**; everything else **Inter**.
- **Derived-vs-read distinction (mandatory)**: counts read directly from the repo are set in LABEL 500; counts this figure *computes by subtraction* (1,145 · 3,226 · 18,229 · 7) are set in ANNOTATION 400 and prefixed with the word `derived`. A reader must be able to tell which numbers were measured and which were arithmetic.
- **Redundant encoding**: survivor vs drop is carried by position (left vs right of the bar), fill state (solid vs hatched), the `✕` overlay and a written count — colour is the least of the four. Greyscale-safe by construction: the only two same-shape fills in Panel B are `NEUTRAL-2` (L* ≈ 80) and hatched `NEUTRAL-3` (L* ≈ 66) separated further by hatch.
- **Dark variant**: swap `PAPER`/`PANEL`/`RULE`/`INK`/`INK-2`/`NEUTRAL-1..4` and each semantic hue to its dark-column value; hatch angles, dash patterns, bar widths and layout identical.

**Annotations & callouts**

- Title: `What the dataset actually is: one prep, one coverslip, one stain — and every cell that fell out on the way`
- Section tag: `EXPERIMENT` · Figure id: `G01`
- Panel A row labels: `DESIGNED` · `EXECUTED`
- Panel A designed chips: `1 plate` · `24 coverslips` · `4 doses × 2 days × 3 stains` · `0 replicates within plate` · status `DESIGN — NOT YET EXECUTED`
- Panel A designed sub-line: `docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md — no result for this plate appears in the notebook`
- Panel A executed chips: `1 well HDF7_2D_26` · `1 biological prep (batch_id = batch0)` · `1 stain channel: Live/Dead (Fixable Blue)` · `1 laser line: 532 nm` · `6 of 20 focal bands collected`
- Panel A executed sub-line: `Save_Session_21_Date_7_7_26.zip · brightfield mosaic 13294 × 14375 px at 0.363 µm/px`
- Panel A gap block: `the gap this figure exists to close`
- Rail rows (stage name / module in mono / surviving count / drop caption):
  1. `Coverslip imaged` / `single pre-stitched .tiff` / `1 (n coverslips)` / —
  2. `Cells segmented` / `labels.npz` / `6,422 (n cells)` / —
  3. `Planner drops: excluded → hull clip → FL gate → per-group cap` / `targeting_export.plan_gated_targets()` / `5,277 (n cells)` / `derived −1,145 · split across n_excluded_manual, n_dropped_outside_hull, n_gate_excluded, groups{} — [PLACEHOLDER — presenter to supply] from {base}.manifest.json`
  4. `Target points planned` / `cell_sampling.points_for_outline()` / `23,468 (n points)` / `cap is 5 points/cell; small outlines yield fewer — realised mean ≈ 4.45`
  5. `Focal bands planned` / `assign_focal_tiles()` / `20 (n bands)` / —
  6. `Cells acquired — 6 bands collected` / `323 · 283 · 361 · 345 · 385 · 354` / `2,051 (n cells)` / `derived −3,226 targeted cells never measured; derived −18,229 planned point spectra never acquired`
  7. `Spectral QC` / `— no module —` / `0 (n spectra rejected)` / `no such stage exists`
  8. `Analysis ingest choke-point` / `analysis_ingest.build_art_from_merged()` / `2,044 (n cells) · 5,239 (n points)` / `derived −7 cells · counted as n_unmatched + n_excluded — [PLACEHOLDER — presenter to supply]`
  9. `Model matrix — mean spectrum AND finite FL` / `livedead_ml_experiment.build_dataset()` / `[PLACEHOLDER — presenter to supply] (n cells)` / `join drops cells with no Live/Dead readout`
- Rail arithmetic-closure strip: `259 + 1,785 = 2,044 cells` · `400 + 4,839 = 5,239 points`
- Gate callout, `OPEN` badge: `0 spectra rejected — no saturation / SNR / off-cell gate exists (external review S1, verified)`
- Panel C block 1 head: `Model matrix`; rows: `[PLACEHOLDER — presenter to supply] cells × 668 wavenumbers` · `1,024 native channels cropped to 370–3100 cm⁻¹` · `2.56 points per cell` · `~7 % positive above the Live/Dead gate`
- Panel C block 2 head: `Within-cell paired subset`; rows: `259 paired cells (1,785 dropped: single-region)` · `400 nuclear points · 4,839 cytoplasm points` · in `INK-2`: `region labels are reconstructed, not stored (external review S2)`
- Panel C chip (uncertainty, mandatory): `n = 2,044 cells · 5,239 points · single batch · single prep`
- Panel D head: `A separate, earlier acquisition — not in any result above`; rows as listed in Layout; warning line: `do not add these to the counts on the left`
- Provenance line: `All counts from Save_Session_21_Date_7_7_26.zip (well HDF7_2D_26) as read on 2026-07-14 / 07-16 / 07-19 · an earlier save of the same well reports 5,285 segmented cells · per-cell exclusion audit in the session's exclusions_log.csv`
- Locator caption: `S01–S18 · BENCH → MODEL`
- Takeaway: `Every number in this deck rests on one prep, one coverslip and one stain: 6,422 segmented cells narrow to 2,044 cells and 5,239 point spectra, and the 24-well plate is a design, not a result.`

**Deliberately omitted**

- The per-counter split of the 1,145-cell planner drop. It is one manifest read away, and inventing a plausible split would be exactly the failure this figure exists to prevent. The four counter *names* appear; the four *values* stay placeholders.
- The blank/negative-control targets (`blank_count: 10`, `blank_min_distance_um: 30.0`). They are not cells and do not belong on a cell-attrition rail; F22 owns them.
- The 40 landmarks, the hull geometry and the RMS gate. The hull clip appears here only as a counted drop; the calibration figure owns why cells fall outside it.
- The band-by-band Z values and the +2.10 µm plane-vs-spline shift. That is the focus-surface figure's claim; here only the band *counts* matter.
- All model performance numbers (ρ ≈ 0.42, AUC ≈ 0.69, PR-AUC, the +0.311 within-cell delta). This figure supplies the denominators; the ML section supplies the results. Putting a result here would give the figure two takeaways.
- The nucleus-mask quality findings (8,366 connected components, 46.5 % of nuclear pixels outside any cell). Real and relevant to row 9b, but they are a mask-quality claim, not an attrition count.
- Any pie chart, any donut, any percentage without its numerator and denominator.
- Timestamps, commit hashes and the full session path inside the graphic; the provenance line carries the file name only.

**Data / assets needed**

Everything on the rail except three quantities is already verified in the repository and listed above. The presenter must supply:

1. **The `counts` block of one real export manifest** — `{base}.manifest.json`, schema `raman-witec-export/1`, written beside the point list (`build_export_manifest()` in `src/raman/targeting/targeting_export.py`). It contains `n_input`, `n_excluded_manual`, `n_matched`, `n_dropped_outside_hull`, `n_gate_excluded`, `n_cells_exported`, `points_per_cell`, `n_tiles`, `n_blanks`, `n_cell_points`, `n_total_spectra` and `groups{}` — i.e. rows 3 and 4 of the rail exactly, with no arithmetic required. Until it is supplied, row 3's split renders as `[PLACEHOLDER — presenter to supply]`.
2. **N of the model matrix** — the number of cells that carry both a per-cell mean spectrum and a finite `Live/Dead` value. Printed by `experiments/livedead_ml_experiment.py` when it builds the dataset; one run on the session prints it.
3. **The `n_unmatched` / `n_excluded` split of the 7-cell ingest drop**, returned by `analysis_ingest.build_art_from_merged`, with the human-readable reasons in the session's bundled `exclusions_log.csv`.

Optional but strong: the plate's true run status (planned / running / complete) so the `DESIGN — NOT YET EXECUTED` chip can be replaced by a fact rather than an absence of evidence; and confirmation of the cell line and passage for well `HDF7_2D_26` — the well id and the notebook's own morphology audit ("the brightfield shows spindly fibroblast-like cells", bounding-box aspect median 1.50, p90 2.75) both point away from round Huh7, but the session does not persist the cell line, so it renders as `[PLACEHOLDER — presenter to supply]` until confirmed. No new imagery is needed; no micrograph belongs on this figure.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide, white `#FFFFFF`, Inter typeface, machine strings in JetBrains Mono, no shadows, no 3D, no gradients. Top-left title in 28 pt: "What the dataset actually is: one prep, one coverslip, one stain — and every cell that fell out on the way"; top-right "G01" above "EXPERIMENT" in 13 pt `#5B6572`. Across the top of the body, two labelled chip rows: "DESIGNED" — a tiny 4×6 well-plate glyph with its A1 corner clipped, drawn in grey with vertical hatching, then chips "1 plate", "24 coverslips", "4 doses × 2 days × 3 stains", "0 replicates within plate", and a vertically-hatched grey status chip "DESIGN — NOT YET EXECUTED"; "EXECUTED" — a small square coverslip token with one corner clipped, then chips "1 well HDF7_2D_26", "1 biological prep (batch0)", a 35 %-blue `#2E74D9` tile labelled "1 stain: Live/Dead" followed by two vertically-hatched grey tiles labelled "further stains — none acquired yet", a small solid green `#17A81A` dot labelled "532 nm", and "6 of 20 focal bands collected". Below left, filling two thirds of the width, a light `#F5F7FA` panel with a thin `#C7CDD6` border containing nine stacked rows: each row has a solid grey `#BFC6CF` horizontal bar whose length is proportional to the surviving count, immediately followed by a `#98A1AC` 45°-hatched stub with a small ✕ showing the cells lost, then a stage name, a mono module name beneath it, and a right-aligned bold count — reading downward 6,422 cells → 5,277 cells → 23,468 points (an indented sub-rail on its own scale) → 2,051 cells → 2,044 cells and 5,239 points → a final row whose count reads "[PLACEHOLDER — presenter to supply]". One row is not a bar but an empty diamond outlined in `#1F2937` on a dotted line, beside a white badge with a red `#C0392B` outline and "!" and the red line "0 spectra rejected — no QC gate exists". Under the last row, in mono: "259 + 1,785 = 2,044 cells · 400 + 4,839 = 5,239 points". Right third, top: a bordered ledger with "Model matrix", "Within-cell paired subset", and a chip reading "n = 2,044 cells · 5,239 points · single batch · single prep". Right third, bottom: a dashed-border box "A separate, earlier acquisition — not in any result above · Huh7 pilot area scan 2026-05-26 · 520 markers → 476 cells · 366 outside / 91 full / 19 partial", with one red line "do not add these to the counts on the left". Bottom-right, an 18-segment mini rail entirely filled `#46618C` captioned "S01–S18 · BENCH → MODEL". Bottom strip: a 3 px `#46618C` left rule, then in 20 pt "Every number in this deck rests on one prep, one coverslip and one stain: 6,422 segmented cells narrow to 2,044 cells and 5,239 point spectra, and the 24-well plate is a design, not a result."

---

### G09 — The live/dead result as an actual plot: predictions, controls, and the estimate that does not exist

**Section:** ML / Experiment · **Priority:** core · **Type:** real-data three-panel result figure (out-of-fold scatter + ROC curves + an honesty ledger)

**Why this figure exists**

The project's single completed end-to-end result — Raman → live/dead stain — currently appears in the deck only as typed digits on cards: F08 prints "ρ ≈ 0.42 / AUC ≈ 0.69" in a claim-vs-evidence table, F12 restates them in an experiment card, F66 restates them again on a metric block. Three slides, no data. An audience that never sees the cloud of cells cannot judge whether ρ ≈ 0.42 is a broad weak trend or a handful of dead outliers dragging a rank statistic, and cannot see that the Raman model separates from the morphology-only and permuted-label controls that `experiments/livedead_ml_experiment.py` already computes and then throws away on stdout. G09 replaces the numeric content of all three cards with one measured plot and inherits their caveats as printed furniture rather than spoken hedges. It is also the figure F63 and F64 are arguing about: F63 documents that the reported winner was chosen by `argmax` over the same pooled out-of-fold vector it reports, and F64 documents that a batch-grouped estimate cannot exist at `n_batches = 1` — so this figure must show the optimistic number *and* an explicitly empty cell where the pessimistic one belongs.

**The one takeaway**

*Raman beats both controls on real cells — and the only estimate we have is the optimistic one.*

**What it must show**

- **Per-cell out-of-fold scatter, continuous arm (primary).** One open marker per cell: x = measured Live/Dead fluorescence, y = the pooled out-of-fold prediction. Source: `experiments/livedead_ml_experiment.py`, `oof_regression()` — 5-fold `StratifiedKFold(shuffle=True)` stratified on decile bins of the continuous target (`strat_bins(y, 10)`), 3 repeats, per-cell predictions averaged across repeats, `SEED = 1234`.
- **The headline statistic with its interval, printed in the panel:** `Spearman ρ = [PLACEHOLDER — presenter to supply] [PLACEHOLDER, PLACEHOLDER] (95 % bootstrap CI, 2 000 resamples over cells)`. The script computes exactly this (`boot_ci`, `n_boot = 2000`, percentiles 2.5/97.5) and prints it; it is not recorded anywhere in the repo, so the presenter must run it and paste. The rounded value quoted deck-wide is ρ ≈ 0.42 (`experiments/README.md:58`).
- **Which model produced the scatter** — the script compares nine approaches (`null`, `morphology-only`, `mean→pls`, `mean→ridge`, `mean→rf`, `mean→hgb`, `allpts→pls`, `allpts→rf`, `allpts→hgb`). The panel must name the one plotted, literally, e.g. `mean → PLS (15 components)`: `[PLACEHOLDER — presenter to supply: the approach name printed by the script]`.
- **The two controls, on the same axes as the model, in the ROC panel:** `morphology-only` = cell area only, `[area, log1p(area)]` → `StandardScaler` + `Ridge(alpha=1.0)` for regression (lines 161–163) / `LogisticRegression(class_weight="balanced")` for binary (lines 223–226); and the **permuted-label null** (labels shuffled across cells, lines 285–291).
- **Binary arm (secondary):** ROC curves for model, morphology-only control, and null. `ROC-AUC = [PLACEHOLDER — presenter to supply] [CI, CI]` per curve; deck-quoted rounded value AUC ≈ 0.69.
- **PR-AUC beside ROC-AUC, because the classes are imbalanced.** The script's own docstring states the class balance is ~7 % positive and that "PR-AUC is the honest one under imbalance". Print `PR-AUC = [PLACEHOLDER] [CI, CI]` and `prevalence floor (PR-AUC of chance) = [PLACEHOLDER]` — the script prints the floor as `yb.mean()`.
- **The FL gate that defines "dead"** — a vertical threshold line on the scatter at the value read from the session's `fl_gates.json`, channel `Live/Dead`, `thresholds[0]`: `gate = [PLACEHOLDER — presenter to supply]`. This is the same cut that makes the binary label, so it visually links the two panels.
- **The dataset chip:** `n = [PLACEHOLDER — presenter to supply] cells with a spectrum and a valid FL readout · [PLACEHOLDER] % positive · [PLACEHOLDER] points/cell · single prep, single session`. All four are printed in the script's header block. The saved session holds 2 044 cells / 5 239 measured points at 2.56 points/cell (`RESEARCH_NOTEBOOK.md`, entry *2026-07-14 — Per-point fluorescence co-localization*), but that is the point-level experiment's join, not this harness's, so record this script's own numbers.
- **The honesty ledger:** reported estimate = repeated stratified 5-fold **over cells within one prep**, no nested model selection; grouped / leave-one-batch-out estimate = **does not exist**, because there is one batch. Sources: `docs/planning/REVIEW_FINDINGS.md:173-175` (selection optimism, confirmed in the project's own dual review) and `docs/superpowers/specs/2026-07-15-ml-tab-design.md:24` ("single-batch, random k-fold (not grouped)").
- **Explicitly NOT shown as a number:** the "dead-class AUC ≈ 0.74" that circulates verbally. That value appears **nowhere in the repository** — not in `RESEARCH_NOTEBOOK.md`, not in `experiments/`, not in `docs/`. Either omit it or draw it as `[PLACEHOLDER — presenter to supply]` with the run that produced it named.

**Layout**

Standard 13.333 × 7.5 in frame. TITLE band top-left; `G09` in ANNOTATION mono top-right above the section tag `ML`.

- **Panel A — cols 1–6 (4.9 in wide), full body height (1.30 → 6.10 in).** Square-ish axes. x-axis `Measured Live/Dead FL (flat-field-corrected outline mean, image units)`, y-axis `Predicted Live/Dead FL (out-of-fold, image units)`. Both ranges and all tick values are `[PLACEHOLDER — presenter to supply]` — do not draw invented ticks; draw 4 tick positions per axis with placeholder labels until the run supplies them. Left and bottom spines only. One open marker per cell, marker Ø 0.055 in, 1 px stroke, no fill, ~35 % opacity so the dense low-FL corner reads as density rather than a blob. A 1 px `RULE` dashed identity line `y = x` corner to corner. A 2 px dashed monotone trend (LOWESS or isotonic median) through the cloud — **not** an OLS regression line: the reported statistic is rank-based, so an OLS line labelled "the Spearman fit" would misstate the method. Vertical 1.5 px `FL1` dashed line at the gate, label riding it. Statistic block sits top-left inside the panel, three lines at LABEL/ANNOTATION.
- **Panel B — cols 7–9 (2.4 in), top of body (1.30 → 3.80 in).** ROC axes, both `(fraction, 0–1)`, ticks `0 · 0.25 · 0.5 · 0.75 · 1.0` on both axes — these are real fixed axes and are drawn as such. 1 px `RULE` chance diagonal. Three curves, directly labelled at their right-hand ends. AUC values printed beside each label. Beneath the axes, two ANNOTATION lines carrying PR-AUC and the prevalence floor.
- **Panel C — cols 7–12 (5.2 in), lower body (4.10 → 6.05 in).** A 3-column × 3-row table-graphic, hairline `RULE` rules only, no fills except the one dotted cell. Header row: *(blank)* · `Continuous — Spearman ρ [95 % CI]` · `Binary — ROC-AUC [95 % CI]`. Row 1 label: `Reported: repeated stratified 5-fold over cells, 3 repeats, 1 prep`; its two value cells carry the placeholders. Row 2 label: `Grouped: leave-one-batch-out` with an `OPEN` badge; its two value cells are empty, outlined 1 px `NEUTRAL-3` dotted, each containing the ANNOTATION line `not estimable — n = 1 prep`. A single ANNOTATION footnote runs under the table.
- **Locator inset** bottom-right at the mandated 2.60 × 0.52 in, right edge on the right margin, bottom 0.10 in above the takeaway strip — Panel C stops at 6.05 in to clear it. Active segments = the MODEL-phase run of the 18-segment rail; caption `S17–S18 · MODEL` (match F19's exact stage numbering for the MODEL phase).
- **TAKEAWAY strip** from y = 6.65 in, 3 px left rule in `RAMAN-532`.

**Color & style application**

- `RAMAN-532` `#17A81A` — the Raman model everywhere: open scatter rings in Panel A, the dashed trend, the dashed ROC curve in Panel B, the takeaway strip's left rule. This is the licensed `PREDICTED` reuse (predictions come *from* Raman) and it is dashed + open-marker throughout, per §2.3.
- `FL1` `#2E74D9` — the live/dead gate line only. The measured stain is Fixable Blue; blue is the honest emission colour and this is its single appearance.
- `INK` `#1F2937` — axis lines, axis titles, panel letters, takeaway sentence. `INK-2` `#5B6572` — ticks, units, footnotes, the statistic block's CI text.
- `NEUTRAL-4` `#6B7480`, **solid**, square markers — the morphology-only (cell-area) control. `NEUTRAL-2` `#BFC6CF`, **dotted** — the permuted-label null. Non-semantic categories, so the neutral value ladder plus line style plus direct labels, never a new hue. Lightness separation between the two is well over the 25 L* floor, and against `RAMAN-532` the redundant encoding is dash-pattern + marker shape, so the panel survives greyscale and deuteranopia.
- `RULE` `#C7CDD6` — identity line, chance diagonal, table rules, panel borders. `PANEL` `#F5F7FA` — panel fill.
- `PROBLEM` `#C0392B` — appears **only** as the outline of the `OPEN` badge on the grouped-estimate row (motif 9, `PANEL` fill + 1.5 px `PROBLEM` outline). No crimson data mark anywhere: crimson and green never encode two arms of one contrast.
- Motifs reused: problem/`OPEN` badge (§6.9), locator inset (§5), dataflow-free plain table-graphic. No cell glyphs, no laser-spot glyphs — this figure is entirely quantitative.
- Dark variant: swap base tokens and use `RAMAN-532` `#3FD13F`, `FL1` `#5B9BF5`, `PROBLEM` `#E8695B`; dash patterns, marker shapes and layout identical.

**Annotations & callouts**

- Title: `The live/dead result as an actual plot: predictions, controls, and the estimate that does not exist`
- Section tag: `ML` · Figure ID: `G09`
- Panel A heading: `A · Predicted vs measured, per cell (out-of-fold)`
- Panel A statistic block:
  `Spearman ρ = [PLACEHOLDER — presenter to supply]`
  `95 % bootstrap CI [PLACEHOLDER, PLACEHOLDER], 2 000 resamples over cells`
  `Model: [PLACEHOLDER — presenter to supply] · 5-fold × 3 repeats · seed 1234`
- Panel A axis titles: `Measured Live/Dead FL (flat-field-corrected outline mean, image units)` · `Predicted Live/Dead FL (out-of-fold, image units)`
- Panel A in-plot labels: `identity (y = x)` on the hairline · `monotone trend (rank), not an OLS fit` on the dashed trend · `Live/Dead gate = [PLACEHOLDER — presenter to supply] (fl_gates.json)` on the vertical line.
- Panel A dataset chip (bottom-left, ANNOTATION): `n = [PLACEHOLDER] cells (spectrum + FL) · [PLACEHOLDER] % above gate · [PLACEHOLDER] points/cell · one prep, one session`
- Panel B heading: `B · Binary arm: FL above gate`
- Panel B axis titles: `False-positive rate (fraction, 0–1)` · `True-positive rate (fraction, 0–1)`
- Panel B curve labels: `Raman → FL   ROC-AUC = [PLACEHOLDER] [CI, CI]` · `Cell area only   ROC-AUC = [PLACEHOLDER] [CI, CI]` · `Permuted labels   ROC-AUC = [PLACEHOLDER] [CI, CI]` · `chance`
- Panel B footnote (two ANNOTATION lines): `PR-AUC (Raman) = [PLACEHOLDER] [CI, CI] — read this one: classes are ~7 % positive.` / `PR-AUC of chance = prevalence = [PLACEHOLDER].`
- Panel C heading: `C · What this estimate is, and what it is not`
- Panel C row labels: `Reported: repeated stratified 5-fold over cells, 3 repeats, 1 prep` · `Grouped: leave-one-batch-out` + badge `OPEN`
- Panel C empty cells: `not estimable — n = 1 prep`
- Panel C footnote: `Optimistic twice over: folds split cells, not batches (F64); and the reported approach was chosen by argmax over this same out-of-fold vector, with no outer held-out split (REVIEW_FINDINGS.md, "selection optimism"; F63).`
- Takeaway: `Raman beats both controls on real cells — and the only estimate we have is the optimistic one.`
- Locator caption: `S17–S18 · MODEL`

**Deliberately omitted**

- The other seven approaches' scatters — one plotted model plus two controls is the comparison; the full nine-row table belongs in speaker notes.
- A separate precision–recall panel — PR-AUC is carried as two annotation lines, which is enough at ~7 % positive without a fourth axis.
- R² and Pearson r, which the script also prints — the primary framing is rank-based, and a second correlation invites the wrong comparison.
- Marginal histograms / density rugs on the scatter — they would push past the 9-object budget for no change in the takeaway.
- Any per-wavenumber importance or spectral inset — that is a different claim (which bands), on a different slide.

**Data / assets needed**

This figure **can** be produced from real data today, but **not** from the app: there is no supervised ML in the shipped application (`docs/superpowers/specs/2026-07-15-ml-tab-design.md:24` — "there is **no supervised ML in the shipped app**"; `src/raman/analysis/ml/` does not exist). It comes from the standalone script, and the script needs two things done to it first.

1. **Script:** `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\experiments\livedead_ml_experiment.py` (309 lines; committed in `da1f1cd`, written 2026-07-09). Read it before running — the CV scheme (`N_SPLITS = 5`, `N_REPEATS = 3`, `SEED = 1234`), the controls (`morphology-only` at lines 161–163, permutation at 285–291) and the metric set are all defined there.
2. **Data:** `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\data\targeting\sessions\Save_Session_21_Date_7_7_26.zip` (1.60 GB, present on disk — this exact path is the script's built-in default at line 253). Note a second file, `Save_Session_21_Date_7_7_26_REPAIRED.zip` (1.65 GB), sits beside it; the script's default is the **non-repaired** one. Record in the caption which file was used. The script reads three members: `band_results.npz`, `mosaic_cells.csv`, `fl_gates.json`.
3. **It does not run as-is.** Line 46 is a bare `import preprocess` after inserting `src/` on the path, but the package migration moved that module to `src\raman\imaging\preprocess.py`, so the import raises `ModuleNotFoundError`. The repo already contains the sanctioned workaround — `experiments\pointfl_colocalization_experiment.py:93-94` does `import raman.imaging.preprocess as _pp` then `sys.modules.setdefault("preprocess", _pp)`. Do the same from a **wrapper in the scratchpad** rather than editing the tracked script:

   ```python
   import sys, os, runpy
   REPO = r"C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project"
   sys.path.insert(0, os.path.join(REPO, "src"))
   import raman.imaging.preprocess as _pp; sys.modules.setdefault("preprocess", _pp)
   sys.argv = ["livedead", os.path.join(REPO, r"data\targeting\sessions\Save_Session_21_Date_7_7_26.zip")]
   runpy.run_path(os.path.join(REPO, r"experiments\livedead_ml_experiment.py"), run_name="__main__")
   ```

   Run from the repo root: `python <wrapper>.py > g09_run.txt`. Everything the caption needs — `N cells (spectrum + FL)`, `features (wn kept)`, `points (MIL arm)`, `binary balance (FL>gate)`, and every ρ / ROC-AUC / PR-AUC with its bootstrap CI — is in that stdout.
4. **What the script does NOT save, and must be made to save.** It prints and discards. Nothing is written to disk: no figure, no CSV, no arrays. `reg_oof` holds the pooled regression out-of-fold vectors in memory (line 275) and is never persisted; the binary predictions are not even retained past the loop (lines 298–305); no ROC coordinates are ever computed (only `roc_auc_score` scalars). To draw G09, add to a **copy of the script in the scratchpad**: (a) `np.savez` of `y`, `yb`, `D["area"]`, the gate threshold, and every approach's pooled out-of-fold vector; (b) `sklearn.metrics.roc_curve` arrays for the plotted model plus both controls; (c) a permutation control on the **binary** arm — today the shuffle control runs only on the regression arm and only for the single best non-null approach with `N_REPEATS = 1`, so the null ROC curve does not exist yet; (d) the printed table dumped to CSV so the numbers in the figure are traceable to a file, not a terminal scrollback.
5. **The grouped estimate genuinely does not exist.** There is one prep / one session, so leave-one-batch-out is not computable — this is a fact to state, not a run to schedule. The nearest relative is the *point-level* grouped-by-cell CV in `experiments\pointfl_colocalization_experiment.py`, which is a different target and a different unit of prediction and must not be presented as the grouped version of this number.
6. **Do not source "dead-class AUC ≈ 0.74" from memory.** A repo-wide grep of `RESEARCH_NOTEBOOK.md`, `docs\` and `experiments\` finds no such value; the only 0.74 in the notebook is the stored-vs-image FL agreement at ≥4 points/cell, which is a different quantity entirely. If the presenter wants a dead-class number, take it from the `DEAD-CELL DETECTION` block of `experiments\pointfl_colocalization_experiment.py` (`dead_detection()`, line 595) and label it with that experiment's definition of "dead" (top-k % of whole-cell-mean FL), or leave the placeholder standing.

**Prompt for a graphics AI**

Draw a flat, 16:9 scientific result figure, 13.333 × 7.5 in, white `#FFFFFF` ground, Inter type, no shadows or gradients. Left half: a square scatter panel, `#F5F7FA` fill with hairline `#C7CDD6` border, bottom and left spines only, hundreds of small open green `#17A81A` rings (one per cell) forming a broad positively-sloped cloud; a thin dashed `#C7CDD6` diagonal labelled `identity (y = x)`; a 2 px dashed green monotone trend labelled `monotone trend (rank), not an OLS fit`; a vertical dashed blue `#2E74D9` line labelled `Live/Dead gate = [PLACEHOLDER — presenter to supply]`; axis titles `Measured Live/Dead FL (flat-field-corrected outline mean, image units)` and `Predicted Live/Dead FL (out-of-fold, image units)` in `#1F2937`; tick labels shown as `[PLACEHOLDER]`. Top right: a small ROC panel, axes 0–1 ticked 0/0.25/0.5/0.75/1.0, hairline chance diagonal, three directly-labelled curves — dashed green `Raman → FL`, solid grey `#6B7480` `Cell area only`, dotted light grey `#BFC6CF` `Permuted labels`. Bottom right: a two-row hairline table headed `Continuous — Spearman ρ` and `Binary — ROC-AUC`; the second row, `Grouped: leave-one-batch-out`, carries a small crimson-outlined `OPEN` badge and two dotted empty cells reading `not estimable — n = 1 prep`. Bottom strip: a 3 px green rule and the sentence `Raman beats both controls on real cells — and the only estimate we have is the optimistic one.`

---

### G10 — One field of the coverslip: the cells, the stain, and the points the laser visits

**Section:** Experiment / Methods · **Priority:** core · **Type:** annotated micrograph panel (real raster + real vector overlays)

**Why this figure exists**
Across 113 schematic figures the audience never once sees a cell, a stain, or a laser point on real pixels — every cell in the deck is the idealised `Cell glyph` motif from §6.1. This figure is the single cheapest repair: it shows one real 436 × 245 µm field of Herb's actual coverslip with the four overlays that the whole platform argument depends on, all of which the app already draws. It rescues the credibility of every downstream schematic (the pipeline flow, the targeting figures, the purity figures) by proving once that the boxes correspond to pixels. It also carries a fact no schematic in the catalog states: the exported point name **is** the join key between a spectrum and a cell, so the audience can read `c760_p0` off the image and then read the same string off the CSV that WITec imports.

**The one takeaway**
*Every green dot is one spectrum, and its name carries the cell it came from — that string is the entire join between Raman and stain.*

**What it must show**

- **The brightfield mosaic**, real pixels, greyscale, not recoloured. Source: `bright_field.tif` inside `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip`; manifest records the original filename `HDF7_2D_26_Brightfield.tif`, shape **13 294 × 14 375 px**.
- **A crop, not the full field.** Recommended hero crop: **1200 × 675 px centred on cell 760** at full-res pixel centroid **(7647.7, 1050.8)**. Verified from `mosaic_cells.csv` in that session: this window contains **24 segmented cells — 22 included, 2 excluded**. At the session's `pixel_size_um: 0.363` that crop is **435.6 × 245.0 µm**.
- **The Cellpose outlines**, drawn as closed polygons from the real per-cell `outline` column (cell 760 has **32 vertices**, cell 763 has **24**). Not redrawn by hand, not smoothed.
- **The fluorescence channel**, the session's single FL channel, named in the manifest literally **`Live & Dead`**, same 13 294 × 14 375 frame, rendered with the app's blue LUT at the app's default **70 % opacity**.
- **The actual exported laser points** on the cells they belong to, with **one legible point-name label**: `c760_p0`. Real accompanying rows from `data/targeting/fixtures/point_list_band_09.csv` (real WITec output, README in that folder): `c760_p0,229.9950,3948.3369` · `c760_p1,315.5143,4019.5893` · `c760_p2,272.6959,3989.6373`.
- **The per-cell point count is not fixed.** In the real exported list c760 carries **3** points and c763 carries **4**, while the session manifest requests `points_per_cell: 5`. `cell_sampling.points_for_outline` returns fewer than N when a cell cannot fit N points at the edge-margin / min-spacing rule ("never a silent truncation", `src/raman/imaging/cell_sampling.py` docstring). [PLACEHOLDER — presenter to confirm that this, rather than an acquisition drop, is why c760 shows 3.]
- **The laser footprint, to scale.** The app prints the string from `_refresh_laser_label`: `532 nm spot Ø <d> µm  (<n> px)`. For the session's recorded objective `50×`, whose NA the code documents as **0.55** (Zeiss LD EC Epiplan-Neofluar DIC 50×/0.55, WD 9.1 mm, `targeting_window.py` ~line 2035), 1.22·λ/NA gives **Ø 1.18 µm**. Typeset the literal string the app shows, not this arithmetic. [PLACEHOLDER — presenter to paste the exact `Spot:` label text.]
- **A real scale bar** with a real unit: set the app's scale bar to **50 µm** (= 138 px at 0.363 µm/px).
- **At least one excluded cell**, in the EXCLUDED encoding, with the honest consequence stated.
- Optional, only if it does not crowd: the segmentation tally the app itself prints for this session — **6 422 cells segmented (1 138 excluded)**.

**Layout**
16:9, 13.333 × 7.5 in. TITLE band 0.45–1.20 in; `G10` in ANNOTATION mono top-right above the section tag `EXPERIMENT`.

- **Panel A (hero), x 0.55 → 8.65 in, y 1.30 → 5.86 in** (8.10 × 4.56, exactly the 16:9 of the 1200 × 675 px crop). The micrograph fills the panel edge to edge — no inner padding, 1 px `RULE` border. All overlays are vector on top: amber outlines, green point disks, blue FL wash, one hatched excluded cell. Scale bar bottom-left inside the image, 0.20 in from each edge. Laser-spot chip bottom-right inside the image.
- **Point callout:** a 1 px `INK-2` leader from the point disk on cell 760 out to the right image margin, ending in a two-line block: the mono name, then the plain-language gloss.
- **Panel B (layer ladder), x 8.87 → 12.78 in**, three stacked strips each 3.91 × 1.18 in, gutter 0.26 in, each with a LABEL heading 0.22 in above it. All three show the SAME 700 × 233 px sub-crop centred on cell 760 (3:1), with layers added one at a time: (1) brightfield only, (2) + outlines, (3) + fluorescence + points. Stack runs y 1.30 → 6.02 in.
- **CSV strip, x 0.55 → 8.65 in, y 5.96 → 6.55 in.** `PANEL` fill, 1 px `RULE`, inner padding 0.18 in. One ANNOTATION caption line + two JetBrains Mono rows at ANNOTATION size.
- **Locator inset** bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at 6.55 in. Active segments = the F19 stages covering segmentation → point placement → point-list export; caption `S<nn>–S<nn> · PLAN` [PLACEHOLDER — presenter to supply the exact stage numbers from F19].
- **TAKEAWAY strip** full width from y 6.65 in, 3 px left rule in `RAMAN-532`.

No axes anywhere — this is imagery, not a plot.

**Color & style application**

- Micrograph raster: true appearance, never inverted. On the dark variant it keeps its greyscale and gains the 1 px `RULE` border (§8).
- `FL1` `#2E74D9` — the `Live & Dead` channel. Honest: Fixable Blue is UV-excited, ~450 nm emission, so blue is the real emission colour and it is also the app's default LUT.
- `CELL-EDGE` `#E8B10A`, 2 px closed strokes — the Cellpose boundaries, and nothing else in this figure. Set the app's outline colour to this via **Display Layers → Cell outlines → colour button** before capture (the app default is pure yellow `[255, 255, 0]`, `layer_display.default_settings`).
- `RAMAN-532` `#17A81A` filled disks with a 1 px `PAPER` halo — the `Laser-spot glyph` motif (§6.3), in the **acquired** fill state (filled disk = a spectrum exists). Drawn at the true 1.18 µm footprint in one place, with the dimension chip; elsewhere at legible size.
- `EXCLUDED` `#98A1AC` + 45° hatch + `✕` — the two excluded cells in the crop.
- `INK` / `INK-2` for the leader line, callout text, and captions. `PANEL` + `RULE` for the CSV strip and the thumbnail frames.
- Reserved-colour discipline: no `NUCLEUS` cyan, no `FL2` magenta, no `SIG` purple in this figure — nuclei are a different figure and must not appear here as an unlabelled fill.
- Redundant encoding: green **and** disk shape for points; amber **and** closed-loop shape for outlines; grey **and** hatch **and** `✕` for excluded; blue **and** a direct in-image label for FL.

**Annotations & callouts**
Title: `One field of the coverslip: the cells, the stain, and the points the laser visits`
Section tag: `EXPERIMENT` · Figure ID: `G10`
Panel A heading: `A · One 436 × 245 µm field — brightfield, Live & Dead, Cellpose outlines, exported targets`
In-image direct labels: `Cellpose outline` (amber) · `Live & Dead stain, fluorescence opacity 70 %` (blue) · `Exported target point — one spectrum` (green) · `Excluded cell — dropped from every analysis` (grey)
Point callout, two lines: `c760_p0` (JetBrains Mono, `RAMAN-532`) / `cell 760, point 0 — the body anchor, placed first` (ANNOTATION, `INK-2`)
Laser chip: `532 nm spot Ø 1.18 µm  (1.22 · λ / NA, 50× / 0.55)` — replace with the literal `Spot:` string read off the app
Scale bar label: `50 µm`
Panel B headings: `B1 · Brightfield` / `B2 · + Cellpose outlines` / `B3 · + fluorescence + exported points`
Points-count note under Panel B: `Points/cell requested: 5. Cell 760 fitted 3, cell 763 fitted 4 — a cell too small to space N points gets fewer, never a silent truncation.`
CSV strip caption: `What WITec Control 6 actually imports — Name, stage X (µm), stage Y (µm), no header`
CSV strip rows: `c760_p0,229.9950,3948.3369` / `c760_p1,315.5143,4019.5893`
CSV strip provenance line: `data/targeting/fixtures/point_list_band_09.csv — real instrument output, band 09`
Locator caption: `S<nn>–S<nn> · PLAN` `[PLACEHOLDER — presenter to supply]`
Takeaway: `Every green dot is one spectrum, and its name carries the cell it came from — that string is the entire join between Raman and stain.`

**Deliberately omitted**

- The app's side panels, buttons, scroll bars and window chrome — §7 forbids UI pixels unless the figure is about a panel; this figure is about the sample.
- The nucleus overlay and the nuclear/cytoplasm point colouring — a second claim, therefore a second figure.
- The landmark hull, the red corner markers and the landmark table — registration is its own figure and would add four more objects here.
- The full 13 294 × 14 375 mosaic view — §7: a crop makes the point, the full field makes cells sub-pixel.
- All remaining point names — one legible string proves the naming contract; 100 of them is texture.

**Data / assets needed**
**Producible from the app today, with one exception: the app never renders point-name text on the canvas** (the only `pg.TextItem` in the targeting window is the scale-bar label, `targeting_window.py:1022`), so the `c760_p0` string must be set as a deck callout drawn verbatim from the CSV — it is real data, just not app-rendered. Everything else is a live overlay.

*Preferred, reproducible (not a screenshot):* extend the existing headless capture harness rather than grabbing pixels by hand. Per `docs/GUI_HARNESS.md`, add a scenario to `_SCENARIOS` in `src/raman/app/gui_capture.py` (signature `(objs, out_dir, settle_ms, cap)`; the existing `_scenario_zoom_lod`, line 713, is the template — it already switches to `Targeting Setup`, finds the `pyqtgraph.PlotWidget`, and drives `vb.setRange(...)`). The new scenario should (1) `router.switch("Targeting Setup")`, (2) set `_state["layer_display"]` outline colour to `[232, 177, 10]` and thickness ~2, (3) `vb.setRange` to the pixel window `x 7048→8248, y 713→1388` (the 1200 × 675 crop about cell 760, in overview coords — divide by `stitch["overview_factor"]`), (4) `gp.save_grab(plots[0], ...)` so only the canvas is captured, not the panels. Deterministic and re-runnable; pin it with a fingerprint JSON like the other scenarios. **This is a repo edit and must be made by the session that owns the repo.**

*Interim, available right now:* `python src/raman/app/gui_capture.py --session data/targeting/sessions/Save_Session_21_Date_7_7_26.zip --out out/gui --scenario zoom_lod` → `out/gui/targeting_zoom_lod.png` (+ `.tree.txt`). It zooms to a fixed 1/40 window near the view centre, so the field is arbitrary; crop the canvas out of the full-widget grab.

*Manual route, if the harness is not used* — real controls, in order, all verified strings: **File → open** `Save_Session_21_Date_7_7_26.zip`; mode **Targeting Setup**; Display group → toggle **Bright Field** ON and **Fluorescence 1** ON (both on = overlay), **Fluorescence Color → Blue**, **Fluorescence Opacity** slider 70; Display Layers → **Cell outlines** visible, opacity 100, thickness 2, colour `#E8B10A`; **Centroids** OFF; **Nucleus (outline+fill)** OFF; **Excluded cells** ON; **Raman points** visible, size ~7, colour `#17A81A`; **Scale bar** ON, length **50 µm**; landmark group → **Show Laser Spot** ON (objective **50×**, NA **0.55**) and copy the `Spot:` label text. To make the green points *acquired* rather than *previewed*, click **Load Band Result** with a real band export (e.g. `data/targeting/fixtures/band_09_result.csv`) — the acquired-point overlay is reconstructed by `_acquired_points_disp` → `nucleus_points.reconstruct_point_positions`. Otherwise tick **Preview points per cell**, which draws the planner's points but in a hard-coded cyan `(0, 200, 255)` that has **no** colour control (`targeting_window.py:1394`).

*Fully offline alternative (best for print, no GUI):* read the session zip directly — members `bright_field.tif`, `fluorescence.tif`, `mosaic_cells.csv` (columns `id, x_px, y_px, area_px, outline, excluded, excl_reason, fl, fl_raw, provenance`; `outline` is a JSON polygon in full-res px) — and place the points with the same pure function the exporter uses, `raman.targeting.targeting_common._sample_points_for_cell(cell, n)`, naming them `f"c{cid}_p{k}"` exactly as `targeting_export._stage_targets_for_cells` does (line 88). Nothing is re-derived or invented. Put that script in the scratchpad, not the repo.

*Honesty caveat that must survive into the speaker notes:* the on-image point positions are **reconstructed geometry** (cell outline + sub-point index), not a log of where the stage physically landed. Do not caption them as measured stage positions. The stage coordinates in the CSV strip are the real exported values.

Per-cell numbers available if a value is wanted on the slide, from `mosaic_cells.csv` of that session: cell 760 — area **6 580 px**, `Live & Dead` mean intensity inside the outline **18 399** (image counts, `fl_channels.cell_mean_intensity`); cell 763 — area **5 614 px**, **22 137**. Convert areas to µm² only after confirming the fitted `um_per_px`.

**Prompt for a graphics AI**
Compose a 13.333 × 7.5 in flat scientific slide, white `#FFFFFF`. Top-left title in Inter 28 pt `#1F2937`: "One field of the coverslip: the cells, the stain, and the points the laser visits"; top-right "G10" and "EXPERIMENT" in 13 pt `#5B6572`. Left, a large greyscale brightfield micrograph of adherent cells filling x 0.55–8.65 in, y 1.30–5.86 in, 1 px `#C7CDD6` border: overlay a translucent blue `#2E74D9` fluorescence wash at 70 % opacity, closed 2 px amber `#E8B10A` outlines tracing about 22 cells, small filled green `#17A81A` dots (2–4 per cell) with thin white halos, and two grey `#98A1AC` 45°-hatched cells each bearing a small `✕`. A thin `#5B6572` leader runs from one green dot to a two-line callout: "c760_p0" in JetBrains Mono green, then "cell 760, point 0 — body anchor" in 13 pt grey. Bottom-left inside the image, a white 50 µm scale bar. Right column x 8.87–12.78 in: three stacked wide 3:1 crops of the same cells, labelled "B1 · Brightfield", "B2 · + Cellpose outlines", "B3 · + fluorescence + exported points". Below the micrograph, a light `#F5F7FA` strip with two monospace rows: "c760_p0,229.9950,3948.3369" and "c760_p1,315.5143,4019.5893". No shadows, no gradients, no icons, no UI chrome.

---
