# Visual System — Raman Virtual-Staining Platform Deck (F01–F113)

One system, 113 figures. Every rule below is binding. Where a figure needs something
this document does not cover, the closest rule wins; do not invent a new colour, a new
font, or a new glyph.

Numbers are never invented. Any quantity a figure needs that is not supplied in the
figure brief is drawn as the literal string `[PLACEHOLDER — presenter to supply]`
in ANNOTATION type, in `INK-2`, never as a plausible-looking number and never as an
unlabelled tick.

---

## 1. DESIGN PRINCIPLES

1. **One takeaway per figure.** Each figure carries exactly one sentence in the bottom
   TAKEAWAY strip, written as a claim ("the label is the bottleneck"), not a topic
   ("fluorescence"). If a figure needs two sentences it is two figures. The title states
   the subject; the takeaway states the finding.
2. **Readable in 20 seconds at the section level.** From 3 m, a viewer must get the
   takeaway from shape and position alone. Test: cover the title and the body text — the
   graphic's silhouette must still sort into its section (Motivation / Experiment /
   Pipeline / Methods / Statistics / ML / Software / Engineering / Problems / Planning /
   Open Questions). Maximum 9 primary graphical objects per panel; anything beyond that
   becomes a second panel or a table-graphic.
3. **Flat only. No 3D, no drop shadows, no bevels, no glows, no rounded-corner "cards"
   with elevation.** Depth is conveyed by fill value and 1-px hairline borders only.
   Perspective plate/coverslip drawings are drawn as orthographic cross-sections, never
   in isometric or perspective projection.
4. **No gradients except where a gradient encodes a real continuous variable.** A
   colour ramp is permitted only for: intensity images, heat/kriging surfaces, focal-Z
   surfaces, probability maps, difference maps, and colourbars. A gradient behind a
   title, box, arrow, or background is forbidden.
5. **No decorative icons.** No clipart microscopes, no lightbulbs, no brains, no rockets,
   no emoji. The only permitted glyphs are the RECURRING MOTIFS in §6, all of which are
   load-bearing (they denote a specific object in the system).
6. **Direct labelling beats legends.** Label the line, the band, the bar, the lane, the
   box, in place, in the object's own colour at LABEL weight. A separate legend key is
   allowed only when >6 categories share one axis and in-place labels would collide; even
   then, the first occurrence of each category is still labelled in place.
7. **Colour is semantic, never decorative.** Every hue in §2 has exactly one meaning
   across all 113 figures. If a figure has categories with no semantic meaning in §2, use
   the NEUTRAL ladder (four values of grey) plus shape, not new hues.
8. **Uncertainty and status are always shown, never implied.** Any estimate carries its
   interval (CI band, error bar, or an explicit "n = …, single batch" chip). Any
   component that is designed-but-not-built carries the BUILD-STATUS stripe (§6.11).
   Schematic/illustrative curves that are not measured data carry the word `SCHEMATIC —
   NOT MEASURED` in the plot area at ANNOTATION size, in `INK-2`, plus a dashed stroke.

---

## 2. COLOR SYSTEM

Three **registers**. A register is a set of meanings that can share a canvas. The
*physical* register (imagery, spectra, cells) and the *system* register (actors, layers)
never appear as data marks on the same axes. Where a figure must mix them (F19 master
flow, F69 master map, F71 data path), the system register owns the boxes and lanes and
the physical register appears only inside thumbnail insets.

### 2.1 Base / paper

| Token | Light hex | Dark-slide hex | Use |
|---|---|---|---|
| `PAPER` | `#FFFFFF` | `#12161B` | Canvas |
| `PANEL` | `#F5F7FA` | `#1B2129` | Panel and inset fill |
| `RULE` | `#C7CDD6` | `#39414B` | Hairlines, grid, table rules, neutral structure |
| `INK` | `#1F2937` | `#EDEFF2` | Primary type, axes, causality arrows |
| `INK-2` | `#5B6572` | `#A6AEB8` | Secondary type, annotation, units, dimension lines |
| `NEUTRAL-1..4` | `#DDE1E7` / `#BFC6CF` / `#98A1AC` / `#6B7480` | `#2A313A` / `#454E59` / `#6E7883` / `#98A1AC` | Non-semantic category ladder (use value order, never hue) |

### 2.2 Physical register — RESERVED

| Token | Hex | Dark hex | Meaning — this and nothing else |
|---|---|---|---|
| `BF` | `#8C9196` stroke / `#E9EBEE` fill | `#9AA3AC` / `#232A32` | Brightfield / label-free imagery, unstained sample, the coverslip itself |
| `RAMAN-532` | `#17A81A` | `#3FD13F` | **RESERVED.** 532 nm excitation, the laser, the laser spot, Raman spectra, Raman-derived axes, and anything predicted *from* Raman |
| `FL1` | `#2E74D9` | `#5B9BF5` | **RESERVED.** Fluorescence channel 1 = the live/dead stain (Fixable Blue, UV-excited, ~450 nm emission). Blue is the honest emission colour |
| `FL2` | `#C24BB8` | `#E07BD8` | **RESERVED.** Fluorescence channel 2 = any second/other stain readout in the multiplex |
| `CELL-EDGE` | `#E8B10A` | `#F5C534` | **RESERVED.** Cell-boundary stroke only. Never a fill, never a bar, never text |
| `NUCLEUS` | `#00A6C0` | `#2FC7DD` | **RESERVED.** Nucleus mask / nuclear region / nuclear points |
| `EXCLUDED` | `#98A1AC` + 45° hatch | `#6E7883` + hatch | **RESERVED encoding.** Excluded cell, rejected point, dropped row. Always hatch + an `✕` overlay, never hue alone |
| `BLANK` | no fill, `#5B6572` dashed 1.5 px outline | no fill, `#A6AEB8` dashed | Blank / negative control / unstained control. Emptiness is the encoding |

**Target points** are the `RAMAN-532` family, differentiated by fill state, because a
target *is* where the laser will land:

- planned / candidate → open ring, 1.5 px `RAMAN-532` **dashed** stroke, no fill
- exported to the instrument → open ring, 1.5 px `RAMAN-532` **solid** stroke, no fill
- acquired (spectrum exists) → **filled** `RAMAN-532` disk, no stroke
- excluded after the fact → `EXCLUDED` hatch disk with `✕`

Orange is **not** in this deck. If a brief asks for "orange", use the state above.

### 2.3 Statistical register — RESERVED

| Token | Hex | Dark hex | Meaning |
|---|---|---|---|
| `SIG` | `#6A3D9A` | `#A87CD6` | **RESERVED.** Statistically significant (after the stated correction). Always solid fill + a filled marker |
| `NS` | `#BFC6CF` | `#454E59` | Not significant. Always open/unfilled marker, 1 px `NEUTRAL-3` stroke |
| `EQUIV` | `#6A3D9A` at 22% tint (`#E1D8EC`) | `#3A2B4D` | Equivalent within ±Δ (TOST pass). Always paired with the drawn ±Δ band |
| `INCONCL` | `#F5F7FA` fill + `NEUTRAL-3` dotted outline | `#1B2129` + dotted | Inconclusive: neither significant nor equivalent |
| `MEASURED` | `INK` `#1F2937` | `#EDEFF2` | Ground truth / measured value. Solid line, filled circle |
| `PREDICTED` | `RAMAN-532` `#17A81A`, **dashed** | `#3FD13F` dashed | Model prediction. This is the single licensed reuse of the reserved green: predictions come *from* Raman. Predicted is always dashed + open marker; measured is always solid + filled |

The four verdict states of F17 / F41 / F47 are exactly: `SIG` (significant, not
equivalent) · `EQUIV` (equivalent within ±Δ) · `INCONCL` · and `SIG+EQUIV` (drawn as
`SIG` fill with a 45° `EQUIV`-tint hatch) — labelled in words on the strip, always.

### 2.4 System register — RESERVED

| Token | Hex | Dark hex | Meaning |
|---|---|---|---|
| `HUMAN` | `#A8623C` | `#D08A62` | Human actor lane, manual/operator step |
| `SOFTWARE` | `#46618C` | `#7C9BC9` | Software actor lane; also **pure / Qt-free** code |
| `INSTRUMENT` | `#3A3F45` | `#8B949E` | Instrument actor lane (WITec, microscope), hardware step |
| `UI-LAYER` | `#A8623C` at 30% tint (`#EDD9CE`) with `HUMAN` 1.5 px stroke | `#3A2A22` + `#D08A62` stroke | Qt-bound / UI code. Deliberately the human hue: UI is where the human touches the software |

Actor and layer colours appear as lane bands at 12% tint, as box strokes, and as 1.5 px
left-edge accent bars on boxes. They never fill a data mark and never appear on an axis.

### 2.5 Problem / fix register — RESERVED

| Token | Hex | Dark hex | Meaning |
|---|---|---|---|
| `PROBLEM` | `#C0392B` | `#E8695B` | **RESERVED.** Defect, bug, failure, wrong number, at-risk consequence, "silently dropped", struck-out/forbidden path |
| `FIX` | `#0F766E` | `#31A79D` | **RESERVED.** The fix, the guard, the choke-point that closes the failure |
| `GATE` | `INK` outline diamond, `PANEL` fill | same | Decision / reject gate (neutral until a branch is taken; reject arm strokes `PROBLEM`, pass arm strokes `INK`) |

`FIX` teal and `NUCLEUS` cyan are close in hue: `FIX` only ever appears as a filled
rounded chip containing a `✓` and a word, or as a 2 px arrow; `NUCLEUS` only ever appears
as a closed ellipse/mask inside a cell glyph. They must never both appear as an unlabelled
area fill in one panel.

### 2.6 Never reuse

`RAMAN-532`, `FL1`, `FL2`, `CELL-EDGE`, `NUCLEUS`, `SIG`, `PROBLEM`, `FIX` are **hard
reserved**. They may not be used for "a category that happened to need a colour", for
emphasis, for a title bar, for a highlight, or for any object other than the meaning in
the table. Non-semantic categories use `NEUTRAL-1..4` + shape + direct labels. If a figure
runs out of neutrals it has too many categories (principle 2).

---

## 3. COLORBLIND + GRAYSCALE SAFETY

**Deuteranopia audit (the real risks in this palette):**

- `RAMAN-532` green vs `PROBLEM` crimson → converge to similar olive/brown. **Rule: green
  and crimson may never encode the two arms of one binary contrast in a single chart.**
  Crimson is confined to badges, struck-out paths, and consequence ledgers; green to
  spectra and points. When both appear (F92, F96, F101), the crimson object is always a
  badge or a struck-through element, never a same-shape sibling of a green one.
- `CELL-EDGE` amber vs `RAMAN-532` green → distinguishable by lightness (amber is the
  lightest saturated colour in the deck). Amber is further constrained to closed 2 px
  outlines; green points are filled disks. Shape carries it.
- `FL1` blue vs `SIG` purple → safe under deuteranopia and protanopia; they also live in
  different registers and rarely co-occur.
- `FL2` magenta vs `SIG` purple → the one genuinely weak pair. They must not co-occur; if
  a stain-artifact figure needs both, the FL2 object is drawn as an image thumbnail with a
  direct text label, not as a mark.

**Redundant-encoding rule (mandatory, no exceptions):** colour never carries meaning
alone. Every colour-coded distinction is paired with at least one of — marker shape
(filled disk / open ring / square / triangle), fill state (solid / hatched / empty), line
style (solid / dashed / dotted), position (separate lane, row, or axis), or a direct text
label. Hatch angles are fixed: 45° = excluded, −45° = equivalent-and-significant, vertical
= planned/not-built, none = measured/built.

**Grayscale test:** every figure must survive conversion to 8-bit grey. Because hues are
paired with shape and fill, the required check is only lightness separation on
same-shape objects: keep ≥25 L* between any two same-shape fills in one panel. The
palette's L* order (light→dark) is: `CELL-EDGE` ≈ 75 · `FL2` ≈ 55 · `RAMAN-532` ≈ 58 ·
`FL1` ≈ 50 · `PROBLEM` ≈ 46 · `SIG` ≈ 40 · `FIX` ≈ 43 · `INSTRUMENT` ≈ 27.

**Continuous data colormaps — the only permitted ones:**

- Sequential (intensity, probability, density, kriging variance, counts): **viridis**
  (primary; already the app's convention), **cividis** when the slide will be printed or
  greyscaled, **magma** for heat/intensity panels only.
- Diverging (signed differences: plane-minus-spline residuals, paired Δ maps, log-ratios):
  **vik** (Crameri) preferred, **RdBu_r** acceptable fallback. Always symmetric limits
  about zero, zero pinned to the neutral midpoint, and the zero tick explicitly labelled.
- Cyclic data: none in this deck. If one appears, use **twilight**.

**Banned outright:** jet, rainbow, hsv, gist_rainbow, nipy_spectral, turbo, and any
hand-built multi-hue ramp. Also banned: colour ramps applied to categorical data.

Every continuous ramp carries a colourbar with units in the label, min/max ticks, and —
for diverging ramps — the zero tick.

---

## 4. TYPOGRAPHY

**One family: Inter.** Fallback chain: Inter → Source Sans 3 → Helvetica Neue → Arial.
No serif, no monospace **except** for literal machine strings — file names, module paths,
point-name strings, code lines, config keys — which are set in **JetBrains Mono**
(fallback: Consolas, Menlo, monospace) at the same pt size as the surrounding step.

**Four-step scale (13.333 × 7.5 in / 16:9 slide):**

| Step | Size | Weight | Use |
|---|---|---|---|
| TITLE | 28 pt | 600 | Figure title, one line, sentence case, top-left |
| HEAD | 20 pt | 600 | Panel headings, phase names, column headers, the takeaway strip |
| LABEL | 16 pt | 500 | Direct labels on the graphic, axis titles, box text, table cells |
| ANNOTATION | 13 pt | 400 | Axis ticks, units, footnotes, provenance, caveats, locator caption |

Nothing below 13 pt. Ever. If text does not fit at 13 pt, remove content (§7), do not
shrink type.

**Weight rules:** 600 for titles, panel heads, and the takeaway. 500 for direct labels on
the graphic and for the one number a figure is about. 400 for everything else. **No
italics for data or labels** — italics only for Latin binomials and mathematical
variables. **No bold-italic. No underline.** ALL-CAPS only for status chips and phase
names, at LABEL size with +40/1000 letterspacing.

**Units rule (mandatory):** every axis label, every dimension line, every standalone
number in a callout carries its unit, in the form `Name (unit)` — e.g.
`Raman shift (cm⁻¹)`, `Focal Z (µm)`, `Cell area (µm²)`, `Wavelength (nm)`,
`Time (h)`, `AUC (unitless)`. Dimensionless quantities are written `(unitless)` or
`(fraction, 0–1)`. Counts are written `(n cells)`, `(n points)`, `(n wavenumbers)`.
Never a bare "Intensity" — write `Intensity (CCD counts)` or `Intensity (L2-normalised,
unitless)` per what is actually plotted. µ is the real micro sign `µ`, superscripts are
real Unicode (`cm⁻¹`, `µm²`, `H₂O₂`).

---

## 5. LAYOUT GRID

**Canvas:** 13.333 × 7.5 in (16:9). Author at 1× in vector units; export per §8.

**Margins:** left/right 0.55 in · top 0.45 in · bottom 0.40 in.

**Vertical structure (fixed for all 113 figures):**

1. `TITLE band` — top, height 0.75 in, left-aligned at the left margin. Title (TITLE
   step) on one line. A right-aligned section tag in ANNOTATION caps (`METHODS`,
   `STATISTICS`, …) sits on the same baseline at the right margin, colour `INK-2`.
2. `FIGURE ID` — `F42` in ANNOTATION mono, `INK-2`, top-right above the section tag.
3. `BODY` — the graphic. Top at 1.30 in, bottom at 6.55 in (5.25 in tall).
4. `TAKEAWAY strip` — full width, from y = 6.65 in, height 0.45 in: a 3 px left rule in
   the figure's dominant semantic colour, then the one-sentence takeaway in HEAD weight
   600, `INK`.

**Columns:** 12 columns across the live width (12.23 in), gutter 0.22 in, column width
0.82 in. Panels snap to column edges. Common splits: 6+6, 8+4, 4+4+4, 3+9, 7+5.

**Panel gutters:** 0.30 in horizontal between panels, 0.26 in vertical. Panel fill
`PANEL` with a 1 px `RULE` border, or no border at all — never a shadow. Inner padding
0.18 in on all sides; no data or label may enter the padding.

**Multi-panel labels:** capital letters `A`, `B`, `C` … at HEAD size, weight 600, `INK`,
placed at the panel's **top-left, outside** the panel box, offset 0.10 in left and 0.02 in
up. No parentheses, no bold-in-a-circle, no lowercase. Reading order is strictly
left-to-right then top-to-bottom.

**LOCATOR INSET (corner, mandatory on every detail figure):**

- Purpose: tell the viewer which stage of the S1–S18 master workflow (F19) this figure
  zooms into.
- Placement: **bottom-right**, its right edge on the right margin, its bottom edge on the
  top of the TAKEAWAY strip minus 0.10 in. Size 2.60 × 0.52 in.
- Content: an 18-segment mini rail, each segment 0.115 in wide with a 0.012 in gap,
  grouped into the six phases by a 0.05 in gap and a phase tick beneath. Inactive segments
  `#DDE1E7` (`NEUTRAL-1`); the active stage(s) filled `SOFTWARE` `#46618C`; a 1 px `INK`
  outline around the active run. Beneath, in ANNOTATION: `S07 · PLAN` (stage number ·
  phase name). If a figure spans a range, write `S05–S08 · PLAN`.
- Phases in order: `BENCH · REGISTER · PLAN · ACQUIRE · RE-JOIN · MODEL`.
- Present on: all Pipeline, Methods, Statistics, ML, Software, Engineering, and Problems
  figures. **Omitted on:** F19, F20, F21 (they are the map itself), and on Motivation,
  Planning, and Open-Questions figures, which instead carry no inset (the space stays
  empty — nothing else may occupy it).

---

## 6. RECURRING MOTIFS

Draw these identically everywhere. Sizes are given at 1× canvas scale; they may scale
uniformly but never change proportion or colour.

1. **Cell glyph** — a closed, slightly irregular blob (Huh7: near-circular, aspect ≈1.1;
   pHDF: spindly, aspect ≈4 with two tapering poles), stroked 2 px `CELL-EDGE`, filled
   `BF` fill `#E9EBEE`. Default width 0.42 in. Never filled with a semantic hue; state is
   shown by overlays, not by recolouring the cell.
2. **Nucleus glyph** — a smaller ellipse centred slightly off-centre inside the cell,
   stroked 1.5 px `NUCLEUS`, filled `NUCLEUS` at 18% tint. Roughly 35–45 % of the cell's
   area. Never drawn without its parent cell.
3. **Laser-spot glyph** — a filled `RAMAN-532` disk with a 1 px `PAPER` halo ring so it
   reads on any background. Whenever the figure is to-scale, its diameter is the true
   1.3 µm footprint and a dimension line labels it `Ø 1.3 µm`; whenever it is not to
   scale, the disk carries the annotation `not to scale`. Fill states per §2.2.
4. **Spectrum sparkline** — a single 1.5 px `RAMAN-532` polyline, x = Raman shift
   increasing left→right, no axis box, no fill under the curve, aspect 4:1, used as a
   stand-in for "a spectrum" inside boxes and table cells. When it represents a
   *prediction input*, it stays green; when it represents a *stain image*, it is replaced
   by the fluorescence-tile motif (a 0.30 in square filled with the channel colour at 35 %
   tint, 1 px channel-colour border).
5. **Coverslip cross-section** — an orthographic side view: a 0.06 in `BF`-stroked
   horizontal slab (the coverslip), a thin `HUMAN`-hued glue bead at each end where it is
   glued into the well, cells sitting on the top surface as flattened cell glyphs, and the
   objective drawn as a truncated `INSTRUMENT` trapezoid above. Always accompanied by a
   dimension line with a real unit.
6. **Three-actor swimlane band** — three stacked horizontal lanes, each 12 % tint of
   `HUMAN` / `SOFTWARE` / `INSTRUMENT` with a 3 px left-edge accent bar in the full
   colour and the lane name in LABEL caps at the left margin. Lane order top→bottom is
   always **Human · Software · Instrument**. Stage boxes sit inside the lane that owns
   them; a box that spans two actors is drawn straddling the lane boundary, never
   duplicated.
7. **Dataflow arrow vs causality arrow** — *dataflow* (an artifact moves): 2 px solid
   `INK-2`, open 30° V-head, and the artifact name in ANNOTATION mono riding the arrow.
   *Causality* (this caused that): 2 px solid `INK`, solid filled triangular head, no
   payload label, and a verb phrase beside it. Never mix heads. A **struck-out /
   forbidden path** is a 2 px `PROBLEM` dashed arrow with a `✕` at its midpoint and the
   reason in ANNOTATION `PROBLEM`.
8. **Problem badge** — a 0.26 in filled `PROBLEM` rounded square (corner radius 0.03 in)
   with a white `!`, followed by a LABEL-weight one-line problem name in `PROBLEM`. Sits
   at the top-left of whatever it indicts.
9. **Fix badge** — the same geometry filled `FIX` with a white `✓` and the word `FIXED`
   or `GUARD` in ANNOTATION caps. `OPEN` items use the problem badge with a `PANEL` fill
   and a 1.5 px `PROBLEM` outline instead of a solid fill.
10. **Gate / reject diamond** — a `GATE` diamond, 0.55 in across, containing the question
    in ANNOTATION. The pass arm exits right (solid `INK` causality arrow, label `PASS`);
    the reject arm exits down (dashed `PROBLEM` arrow, label `REJECT →` plus what the
    rejection forces instead). Every gate in the deck uses this exact geometry.
11. **Architecture layer-block** — a rectangle, `PANEL` fill, 1 px `RULE` border, with a
    4 px left accent bar in `SOFTWARE` (pure/Qt-free) or `UI-LAYER` (Qt-bound). Package
    name in LABEL mono, one-line role in ANNOTATION beneath. A **BUILD-STATUS stripe**
    runs along its bottom edge, 4 px tall, full block width: solid `SOFTWARE` = BUILT ·
    vertical-hatched `NEUTRAL-3` = SPECIFIED, NOT BUILT · `NEUTRAL-2` 50 % = PARTLY BUILT
    · dotted `NEUTRAL-3` = PAUSED. The status word is printed in ANNOTATION caps at the
    block's bottom-right.

---

## 7. WHAT TO OMIT

Leave all of the following out. They cost attention and buy nothing.

- Legends that restate what a direct label already says; colour keys for ≤6 categories.
- Chart junk: gridlines denser than 5 per axis, minor ticks, tick marks pointing outward
  *and* inward, axis spines on the top and right, boxed plot frames, background fills
  inside axes.
- Redundant axes: a second y-axis when both series share a unit; a zero-suppressed axis
  without an explicit break mark.
- Any 3D effect, shadow, bevel, glow, reflection, texture, paper grain, or "glass".
- Decorative icons, stock photography, mascots, emoji, arrows-with-personality, hand-drawn
  styling, and any rounded "app card" look.
- Company/vendor logos, napari/Qt/Python branding, university crests.
- Full code listings. Show at most 3 lines of literal code, in mono, only when the exact
  text is the point (F94, F96, F97).
- Full file paths as decoration. Show the module basename (`analysis_ingest.py`); show a
  full path only when the figure is *about* the path.
- Precise UI chrome: window title bars, menus, scrollbars, cursor arrows, tab strips —
  unless the figure is specifically about a mode or a panel, in which case draw the
  panel's block structure, not its pixels.
- Every parameter of every algorithm. Show only the parameters the takeaway depends on;
  push the rest to the speaker notes.
- Sample micrographs at full field when a 0.6 in crop makes the point.
- Timestamps, version hashes, author names, dates *inside* the graphic (they belong in
  the deck's footer, if anywhere).
- "n.s." asterisk ladders (`*`, `**`, `***`) as the only significance encoding — use the
  `SIG`/`NS` encoding plus the actual quantity and its interval.
- Titles that restate the section ("Methods"), and takeaways that restate the title.

---

## 8. EXPORT SPEC

- **Vector first.** Author and export **SVG** (deck-embed) and **PDF** (print/archive).
  Text stays live text — never outlined, never rasterised. Only true raster content
  (micrographs, intensity maps, probability maps) is embedded as raster, at ≥300 ppi at
  its placed size, PNG, no JPEG artefacts on scientific imagery.
- **Raster fallback:** PNG at 3840 × 2160 (288 ppi at 13.333 × 7.5 in), sRGB, no alpha on
  the light variant.
- **Canvas:** exactly 13.333 × 7.5 in. No bleed, no crop marks.
- **Minimum projected font size:** 13 pt at 1× canvas, which is the ANNOTATION step. This
  is the hard floor for every glyph including tick labels, colourbar ticks, and the
  locator caption. Verify by exporting at 25 % and confirming ANNOTATION text is still
  legible on screen.
- **Strokes:** minimum 1 px at 1× (hairlines never below 0.75 pt in PDF). Data lines
  1.5–2 px. Dashes: `4,3` for dashed, `1,3` for dotted, at 1× — scale dashes with the
  stroke, never with the figure.
- **Fonts embedded** in PDF (subset). If Inter is unavailable to the renderer, substitute
  the full fallback chain — never let a renderer pick its own default.
- **Dark-slide variant rule:** every figure is authored once and exported twice. The dark
  variant swaps `PAPER`, `PANEL`, `RULE`, `INK`, `INK-2`, and `NEUTRAL-1..4` to the
  dark-column values in §2.1, and swaps each semantic hue to its dark-column value in
  §2.2–2.5 — **hues are never changed, only lightened for contrast**. Hatch patterns,
  dash patterns, marker shapes, and layout are identical between variants. Raster
  micrographs are never inverted; they keep their true appearance and instead get a 1 px
  `RULE` border so they do not float on the dark field. Colormaps are unchanged (viridis,
  cividis, magma, vik all read on both). Every exported pair must satisfy ≥4.5:1 contrast
  for LABEL/ANNOTATION text and ≥3:1 for graphical strokes against its own background.
- **File naming:** `F##_short-slug_light.svg` / `F##_short-slug_dark.svg`, zero-padded to
  two digits (`F07`, `F113`).
