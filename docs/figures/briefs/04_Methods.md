# Methods — 17 figures

| ID | Status | Priority | Title |
|---|---|---|---|
| F28 | MERGE→F24 | core | The pixel→stage fit, and where it is allowed to be trusted |
| F29 | MERGE→F90 | core | Tiled Cellpose: core, halo, and the centroid-in-core rule |
| F30 | KEEP | supporting | Nuclei from label-free brightfield: one inference, two thresholds |
| F31 | MERGE→F04 | core | The stain and the Raman window do not overlap |
| F32 | MERGE→G03 | core | One number: how a per-cell fluorescence readout is computed |
| F33 | KEEP | core | Two different 'backgrounds', two different arithmetics |
| F34 | KEEP | core | Where the laser actually lands inside a cell |
| F35 | KEEP | core | Keeping every cell in focus: the surface, the bands, and the ±tolerance guarantee |
| F36 | KEEP | core | What the preprocessing actually does, quantified |
| F37 | MERGE→F100 | core | One band, two biomolecules — the overlap problem, measured |
| F38 | KEEP | core | What is one row? point → cell → group |
| F39 | KEEP | core | One door: the ingest choke-point and its audit trail |
| F40 | MERGE→F48 | supporting | Is the finding composition, or is it the preprocessing? |
| F41 | MERGE→F67 | supporting | Proving the model is not reading the stain |
| G03 | KEEP | core | Validating the ground truth: the controls the viability label has never been given |
| G04 | KEEP | core | Spectral quality: what the detector actually delivered, and what nothing checks |
| G11 | KEEP | core | Where live and dead cells actually differ: mean spectra and the surviving wavenumbers |

---

> **REVISION: MERGE→F24** — Four frames plus the fit joining two of them. F28's residual (a few micrometres, inside the hull) becomes the trust annotation on that arrow.

### F28 — The pixel→stage fit, and where it is allowed to be trusted

**Section:** Methods · **Priority:** core · **Type:** schematic + equation panel: clicked pairs as complex z, A=[z,1] lstsq with |a|=scale and arg(a)=rotation; brightfield inset with the hull polygon, greyed out-of-hull cells, and true-scale worst-residual vs laser-spot circles

**Why this figure exists**

Every exported WITec coordinate and therefore every per-cell spectrum in this platform passes through one hand-fitted transform from brightfield pixels to stage micrometres, so "how do you know the laser hit the cell you segmented?" is the first methods question a reviewer asks. The mechanism is three lines of numpy that hide an elegant trick — writing each 2-D point as a complex number turns scale + rotation + translation into an ordinary linear least squares in two complex unknowns — and that construction is worth showing because it also explains the transform's one provable limitation: no complex `a` can mirror, which is why handedness is applied to the source points *before* the fit and chosen by trying all three options. Without this slide a talk asserts sub-cellular targeting accuracy and offers no number and no boundary. With it, the two defensibility guards land in the same frame: the fit is used only inside the convex hull of the landmarks (dropped cells are counted and require operator confirmation), and the worst-case positioning wobble is drawn to scale beside the diffraction-limited laser spot.

**The one takeaway**

*A 4-DOF complex-least-squares fit to hand-placed landmarks maps brightfield pixels to stage micrometres, is used only inside those landmarks' convex hull, and lands within a few micrometres — several times the laser spot but a small fraction of a cell.*

**What it must show**

Panel A — the fit (all verified in `src/raman/imaging/registration.py` and `src/raman/imaging/landmark_fit.py`):

- Clicked landmark pairs packed as complex numbers: source `z = x + i·y` in **brightfield pixels (px)**, target `w = X + i·Y` in **stage (µm)** — `registration.py:107-108`. Point arrays are `(N, 2)` ordered `(x, y) = (col, row)` — `registration.py:13`.
- The forward model as literal text: `target = a·mirror(source) + b`, `a` and `b` complex — `registration.py:35, 95-111`.
- The solve, as literal machine strings: `A = np.column_stack([z, np.ones_like(z)])` and `(a, b), *_ = np.linalg.lstsq(A, w, rcond=None)` — `registration.py:109-110`.
- The two readouts: `|a| = scale (µm/px)` and `arg(a) = rotation (degrees)` — `registration.py:50-56`.
- DOF accounting: 2 complex unknowns = 4 real DOF; the code raises below N = 2 pairs, and the workflow's `min_landmarks` default is **3**, "the math needs 2 for similarity, but 3+ lets us measure overdetermined-fit residuals" — `landmark_fit.py:49, 59-61`; `configs/config.yaml:152` `landmark_min_count: 3`.
- The mirror the construction cannot express, struck out: a similarity cannot mirror, so `auto_flip` fits candidates `[None, "x", "y"]` and keeps the lowest RMS — `landmark_fit.py:95-118`. Flip convention `source_size = (H, W) = ndarray.shape`; `"x"` mirrors columns about `W − 1`, `"y"` mirrors rows about `H − 1` — `registration.py:77-92`.

Panel B — where it is trusted, and by how much:

- Trust region = convex hull of the **complete** landmarks (pixel *and* stage both filled), via `scipy.spatial.ConvexHull`; returns `None` for < 3 points or collinear points — `src/raman/core/landmarks.py:106-127`.
- Cells clipped in overview space by `matplotlib.path.Path.contains_points` on centroids `(x/fac, y/fac)`; the function returns `(kept_cells, n_outside)` — the dropped count is returned, never absorbed — `landmarks.py:130-146`.
- Dropping any cell requires operator confirmation before the point list is written: `export_needs_confirm(summary)` is True when `n_dropped_outside_hull > 0` — `src/raman/targeting/targeting_export.py:241-245`.
- Residual definition: per-landmark Euclidean distance `‖T(src) − dst‖` in target units, i.e. µm — `registration.py:142-145`.
- Real fitted values, day-0 acquisition session `Save_Session_21_Date_7_7_26.zip` (created 2026-07-07), `RESEARCH_NOTEBOOK.md` entry "2026-07-17 — The stage is square", table at ~lines 2915-2925: **40 complete landmarks**, spanning x 1701–13866 px, y 447–12743 px of a 13294 × 14375 brightfield; **fitted scale 0.7566 µm/px**; **similarity fit RMS 2.21 µm**; **worst single-landmark residual 4.17 µm**; worst leave-one-out residual 4.44 µm (median 1.95 µm).
- Operator gate: `landmark_max_rms_residual_um: 5.0` — export is blocked above it — `configs/config.yaml:163`; `targeting_export.py:373-375`.
- Error circle radius = worst residual in pixels, `_fit_worst_px = worst_um / um_per_px`; refused with an explanatory dialog until ≥ 3 complete landmarks exist — `src/raman/targeting/targeting_registration.py:215-217, 507-517`.
- Laser-spot circle radius = half the diffraction-limited (Airy) diameter `d = 1.22·λ/NA`; λ = 532 nm always (`configs/config.yaml:23`), NA default **0.50** for the 20× "Zeiss EC Epiplan-Neofluar Dic 20x / 0.5" (`configs/config.yaml:22`) → **d = 1.30 µm** (1.22 × 0.532 / 0.50 = 1.298). Pinned in the GUI golden as the literal string `532 nm spot Ø 1.30 µm  (1.7 px)` — `targeting_registration.py:65-76`; `RESEARCH_NOTEBOOK.md:6752`. Airy diameter was chosen over FWHM so the footprint is not under-stated — `RESEARCH_NOTEBOOK.md:11363-11366`.
- **True-scale ratio to draw:** worst-residual circle diameter 8.34 µm (radius 4.17 µm) against laser-spot diameter 1.30 µm = **6.4 : 1**. RMS 2.21 µm is 1.7× the spot diameter.
- **Cell diameter for the true-scale glyph: [PLACEHOLDER — presenter to supply]** — no measured Huh7 / pHDF diameter exists in the repo. The app's *fallback assumption* is a ~15 µm cell (`src/raman/targeting/targeting_segmentation.py:101-103`) and the debris cutoff is `min_cell_area_um2: 40.0` (`configs/config.yaml:128, 178`); the live readout expresses RMS as a percentage of the cellpose-measured `avg_cell_diam_px` (`targeting_registration.py:229-231`). If the presenter supplies nothing, draw the cell at 15 µm and label it `cell Ø 15 µm (app fallback assumption, not measured)`.
- **Count of greyed out-of-hull cells: [PLACEHOLDER — presenter to supply].** Context that *is* verified: the real session segmented 6,422 cells (`RESEARCH_NOTEBOOK.md:3384`) and the export planner ran over 5,277 in-hull cells (`RESEARCH_NOTEBOOK.md:4444`), but those two counts come from different pipeline stages (the second is post-exclusion), so their difference is **not** the hull-drop count.

**Layout**

13.333 × 7.5 in, 16:9. Title band at top-left, `F28` in ANNOTATION mono top-right above the right-aligned section tag `METHODS`. Body occupies y = 1.30 → 5.93 in. Two panels on a 5 + 7 column split, 0.30 in gutter.

**Panel A (left, 4.85 in wide, ~40 % of body area) — "The fit is complex least squares."** Three stacked rows inside one `PANEL` block with 0.18 in inner padding.
- Row A1 (top, ~40 % of panel height): two small square frames side by side, 1.45 in each, 0.35 in apart, joined by a single dataflow arrow. Left frame: axes `x (px)` horizontal, `y (px)` vertical, no spines top/right, 5 filled landmark disks scattered, frame caption `z = x + i·y   (BF pixel)`. Right frame: axes `X (µm)`, `Y (µm)`, the same 5 disks rotated ~20° and uniformly enlarged, caption `w = X + i·Y   (stage µm)`. Arrow payload label rides the arrow: `w = a·z + b`. No gridlines.
- Row A2 (middle, ~35 %): a layer-block with a 4 px `SOFTWARE` left accent bar (this is pure, Qt-free numpy) containing exactly three mono lines and two annotations:
  `A = column_stack([z, ones])`
  `(a, b) = lstsq(A, w)`
  then two LABEL lines: `|a| = 0.7566 µm/px  (scale)` and `arg(a) = rotation (°)`. Beneath, ANNOTATION: `2 complex unknowns = 4 real DOF · N ≥ 3 landmarks (over-determined)`. Module basename in ANNOTATION mono bottom-right of the block: `registration.py`.
- Row A3 (bottom, ~25 %): the handedness strip. On the left, the struck-out object: the text `mirror inside a·z + b` with a 2 px dashed strike-through and a `✕` at its midpoint, reason beneath in ANNOTATION: `a similarity cannot mirror`. On the right, three small chips in a row labelled `None`, `'x'`, `'y'`; one chip (any) carries a 1.5 px `INK` outline and the caption `keep lowest RMS`. Strip caption: `flip applied to the SOURCE points, before the fit`.

**Panel B (right, 7.08 in wide, ~60 % of body area) — "Where it is trusted, and by how much."** Two stacked elements.
- B1 (top, ~62 % of panel height): a brightfield field, either a real 300 × 300 µm crop or a flat `BF`-fill rectangle. Over it, ~18 cell glyphs. A closed hull polygon (6–8 vertices, non-self-intersecting) encloses ~13 of them; 5 sit outside. Landmark markers sit exactly on the hull vertices. Direct labels: `Convex hull of the complete landmarks` on the polygon edge; `outside hull → dropped, counted, confirmed` with a leader to the outside cells; `n dropped = [PLACEHOLDER — presenter to supply]`. One `FIX` chip at the top-left of the polygon reading `✓ GUARD` + `no extrapolation`. A 100 µm scale bar with the label `100 µm` bottom-left.
- B2 (bottom, ~38 %): the true-scale inset, drawn at a **stated magnification** (e.g. 1 in = 6 µm) with its own 5 µm scale bar. One cell glyph. Concentric on it: an open dashed circle of radius 4.17 µm and a filled disk of diameter 1.30 µm. A dimension line runs across each. Below, a single ANNOTATION line of verified numbers: `40 landmarks · scale 0.7566 µm/px · fit RMS 2.21 µm · worst residual 4.17 µm · gate 5.0 µm`.

Reading order: A1 → A2 → A3 → B1 → B2. Locator inset bottom-right, right edge on the right margin, bottom edge at y = 6.55 in, 2.60 × 0.52 in: 18-segment rail, active segment in the `REGISTER` phase, caption `S## · REGISTER` where `##` is taken from the F19 master numbering. Takeaway strip from y = 6.65 in, 0.45 in tall, 3 px `SOFTWARE` left rule.

**Color & style application**

- `PAPER #FFFFFF` canvas, `PANEL #F5F7FA` panel fills, 1 px `RULE #C7CDD6` borders, `INK #1F2937` type and axes, `INK-2 #5B6572` units/annotation. Dark variant swaps to `#12161B / #1B2129 / #39414B / #EDEFF2 / #A6AEB8`; hues lighten per §2.1–2.5, layout identical.
- `HUMAN #A8623C` — filled disks for the **hand-placed landmarks** in both A1 frames and on the B1 hull vertices. This is the licensed meaning: a manual/operator step. Redundantly encoded as filled disk + the direct label `hand-placed landmark`.
- `SOFTWARE #46618C` — 4 px left accent bar on the A2 equation block (pure, Qt-free code) and the takeaway strip's left rule. Never a data mark.
- `INK #1F2937` — the hull polygon stroke (2 px solid), all causality/dataflow arrow bodies, axes. The hull is neutral structure, not a `FIX` area fill.
- `FIX #0F766E` — one filled rounded chip only, `✓ GUARD / no extrapolation`, per §2.5's chip-or-arrow constraint.
- `CELL-EDGE #E8B10A` — 2 px closed outlines on the in-hull cell glyphs, `BF` fill `#E9EBEE`. Motif §6.1.
- `EXCLUDED #98A1AC` + 45° hatch + `✕` — the out-of-hull cells. Hue alone never carries it.
- `RAMAN-532 #17A81A` — the laser-spot glyph in B2 only: filled disk, 1 px `PAPER` halo ring, true 1.30 µm diameter, dimension line `Ø 1.30 µm`. Motif §6.3.
- `PROBLEM #C0392B` — exactly one use, the struck-out `mirror inside a·z + b` in A3, as a dashed strike + `✕` + reason. It never appears as a same-shape sibling of the green disk (they are in different panels).
- **Deliberate deviation to state in speaker notes:** the app draws the error circle in red; here it is an `INK` 1.5 px **dashed open** circle, because a crimson circle beside the reserved green laser disk is exactly the deuteranopia pair §3 forbids. Distinction is carried by fill state (open dashed vs filled) plus direct labels.
- Typography: Inter throughout; JetBrains Mono only for `A = column_stack([z, ones])`, `(a, b) = lstsq(A, w)`, `registration.py`, `landmark_fit.py`, `F28`. Nothing below 13 pt.

**Annotations & callouts**

- Title: `The pixel→stage fit, and where it is allowed to be trusted`
- Panel heads: `A  Four numbers from hand-placed pairs` · `B  Trusted inside the hull, to a few micrometres`
- A1: `z = x + i·y   (BF pixel)` · `w = X + i·Y   (stage µm)` · `w = a·z + b` · `hand-placed landmark`
- A2: `A = column_stack([z, ones])` · `(a, b) = lstsq(A, w)` · `|a| = 0.7566 µm/px  (scale)` · `arg(a) = rotation (°)` · `2 complex unknowns = 4 real DOF · N ≥ 3 landmarks (over-determined)` · `registration.py`
- A3: `mirror inside a·z + b` (struck out) · `a similarity cannot mirror` · `None` `'x'` `'y'` · `keep lowest RMS` · `flip applied to the SOURCE points, before the fit`
- B1: `Convex hull of the complete landmarks` · `outside hull → dropped, counted, confirmed` · `n dropped = [PLACEHOLDER — presenter to supply]` · `✓ GUARD  no extrapolation` · `100 µm`
- B2: `Worst landmark residual  r = 4.17 µm` · `Laser spot  Ø 1.30 µm  (1.22·λ/NA, λ = 532 nm, NA 0.50)` · `cell Ø [PLACEHOLDER — presenter to supply]` · `5 µm` · `drawn at true relative scale`
- Numbers strip: `40 landmarks · scale 0.7566 µm/px · fit RMS 2.21 µm · worst residual 4.17 µm · gate 5.0 µm`
- Locator caption: `S## · REGISTER`
- Takeaway: `Four numbers fit from hand-placed pairs, used only inside their own hull, land within a few micrometres — several laser spots, a fraction of a cell.`

**Deliberately omitted**

- Leave-one-out (PRESS) residuals and the `affine_gain_um` shear check — a separate reliability claim; one takeaway per figure.
- The second, tighter Z-complete hull used for focal banding — coincides with this hull on the real well (0 cells dropped), so it adds a box and no information here.
- The `verify_inherited_scale` cross-visit scale comparison and the 2 % tolerance — that belongs to the re-acquisition figure.
- The per-landmark residual table and the app's row highlighting — UI chrome; the worst residual is the only number the takeaway rests on.
- Stage-orthogonality and anisotropy numbers (89.9903°, 0.071 %) — real, but they answer "is a similarity adequate", a different question.

**Data / assets needed**

- Optional but preferred: a downsampled brightfield crop for B1, exported from the day-0 session `Save_Session_21_Date_7_7_26.zip` (13294 × 14375 px, 0.7566 µm/px). Embed as PNG ≥ 300 ppi at placed size. If unavailable, B1 is fully schematic on a flat `BF` fill and must carry no implied micrograph detail.
- Presenter must supply: the measured mean cell diameter in µm for the B2 true-scale glyph, and `n_dropped_outside_hull` for the B1 callout. Both are drawn as the literal placeholder string until supplied.
- Everything else is verified in-repo: `src/raman/imaging/registration.py`, `src/raman/imaging/landmark_fit.py`, `src/raman/core/landmarks.py`, `src/raman/targeting/targeting_export.py`, `src/raman/targeting/targeting_registration.py`, `configs/config.yaml`, `RESEARCH_NOTEBOOK.md`.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in white (#FFFFFF) scientific slide, Inter type, no shadows or 3D. Title top-left: "The pixel→stage fit, and where it is allowed to be trusted"; "F28" and "METHODS" top-right in #5B6572. Two panels on a 5+7 split, fill #F5F7FA, 1 px #C7CDD6 borders. Left panel "A": two small square axis frames ("z = x + i·y (BF pixel)" and "w = X + i·Y (stage µm)") each holding five filled #A8623C dots, joined by a grey arrow labelled "w = a·z + b"; below, a block with a 4 px #46618C left bar containing monospace lines "A = column_stack([z, ones])", "(a, b) = lstsq(A, w)", then "|a| = 0.7566 µm/px (scale)", "arg(a) = rotation (°)", "2 complex unknowns = 4 real DOF"; below that, "mirror inside a·z + b" struck through in dashed #C0392B with an ✕ and the words "a similarity cannot mirror", beside three chips "None / 'x' / 'y'" captioned "keep lowest RMS". Right panel "B": a pale grey brightfield field with ~18 cell blobs outlined 2 px #E8B10A; a solid 2 px #1F2937 convex-hull polygon encloses thirteen, five outside are grey #98A1AC with 45° hatch and ✕, labelled "outside hull → dropped, counted, confirmed"; a teal #0F766E chip reads "✓ GUARD no extrapolation". Beneath, a true-scale inset: one cell, a dashed #1F2937 open circle "Worst landmark residual r = 4.17 µm", and a small filled #17A81A disk "Laser spot Ø 1.30 µm", with a 5 µm scale bar. Bottom strip, 3 px #46618C rule: "Four numbers fit from hand-placed pairs, used only inside their own hull, land within a few micrometres — several laser spots, a fraction of a cell."

---

> **REVISION: MERGE→F90** — Core/halo/centroid-in-core and the seam that double-counted spindly cells are the rule and its failure. Merging strengthens a protected Problems slide.

### F29 — Tiled Cellpose: core, halo, and the centroid-in-core rule

**Section:** Methods · **Priority:** core · **Type:** block-grid schematic with core/halo shading, one cell straddling a seam with its centroid marked, plus a compact parameter table

**Why this figure exists**

The stitched brightfield mosaic is gigapixel-scale and cannot be handed to Cellpose in one pass (`segment_mosaic.py:3`), so cells are detected in overlapping blocks. The moment an audience hears "tiled", the question in their head is *what happens to a cell sitting on a seam — is it counted twice, or lost?* That question is not cosmetic: the cell table this step emits defines the population every downstream number is computed over, because each cell becomes a targeted stage coordinate, a per-cell FL readout, and a row in the ML dataset. Without this figure the speaker is reduced to describing a geometric rule in words, which takes a minute and convinces nobody; with it, the rule is obvious in three seconds. It also lets the speaker make two credibility points cheaply — the block size is *measured against the actual GPU* by running the segmenter and halving on out-of-memory rather than guessed, and an in-module self-test asserts zero duplicates across planted seams.

**The one takeaway**

*Every block owns a non-overlapping core plus a halo, and a cell is kept only by the block whose core contains its centroid — so a cell straddling a seam is counted exactly once.*

**What it must show**

- A mosaic rectangle subdivided into a 3 × 2 grid of **non-overlapping cores** — the cores tile the image exactly, `for cy0 in range(0, H, block) / for cx0 in range(0, W, block)` (`src/raman/imaging/segment_mosaic.py:42-45`). Mosaic pixel dimensions W × H: `[PLACEHOLDER — presenter to supply]`.
- For **one** block only, its **read region = core padded by `margin` on every side, clamped to the mosaic** (`segment_mosaic.py:46-49`). Labelled `Read region = core + halo`.
- A dimension line on the halo: **`halo (margin) = 128 px`**. Verified value: the app sets `margin = max(128, int(round(diam))) if diam else 128`, so with the diameter spinbox at its default `0 = auto` the halo is exactly 128 px (`src/raman/targeting/targeting_segmentation.py:285`).
- **One cell glyph straddling the vertical seam** between two cores, most of its body on the right side, with its **centroid** marked as a distinct point.
- The **keep rule written literally**, half-open in both axes: `cx0 ≤ x < cx1  and  cy0 ≤ y < cy1` (`segment_mosaic.py:199`). Half-openness is unit-tested: a disk whose centroid lands exactly on the seam goes to the right-hand core and is returned once (`src/raman/imaging/test_segment_mosaic.py:169-185`).
- Two verdict chips on the straddling cell: **`KEEP` for the block whose core holds the centroid**, **`drop` for its neighbour** — the neighbour segmented the same cell inside its halo and discards it.
- A compact **parameter table** (verified values only):
  - `Halo (margin)` — `max(128, cell diameter) px`; 128 px at the default (`targeting_segmentation.py:285`)
  - `Cell diameter` — operator spinbox, range `0–400 px`, default `0 = auto` (`src/raman/targeting/targeting_window.py:1219-1223`)
  - `Block size — chosen` — GPU: `side = √(free VRAM × 0.5 / 700 B per block-pixel)`, snapped down to a multiple of 512, clamped to `[1024, 6144] px` and to the image; CPU: `3072 px` (`segment_mosaic.py:341-359`)
  - `Block size — measured` — `autotune_block` runs the real segmenter on a centre crop and **halves the block on CUDA out-of-memory**, floor `1024 px`; also serves as model warm-up (`segment_mosaic.py:376-403`)
  - `Segmenter` — Cellpose v3 → `models.Cellpose(model_type='cyto3')`; v4 → `models.CellposeModel` (cellpose-SAM); `diameter=None` when auto (`segment_mosaic.py:302-326`)
  - `Per-cell measurement` — centroid from `scipy.ndimage.center_of_mass`, area from `np.bincount` of the block label array (`segment_mosaic.py:162-186`)
  - `Output` — a cell table `{id, x, y, area_px}` in full-res mosaic pixels; **no gigapixel label image is ever built** (`segment_mosaic.py:12-14, 229`)
- A **`✓ GUARD` badge** carrying the self-test assertion, verbatim in substance: disjoint bright disks of **radius 12 px** on a **1000 × 1000 px** canvas, **block = 512 px, halo = 64 px**, so the `x = 512` and `y = 512` seams cut several disks — every disk matched **within 3 px** and **0 duplicates** (`segment_mosaic.py:425-466`; mirrored as pytest at `test_segment_mosaic.py:138-166`, which additionally pins `area_px = 441` and ids `1…N`).
- An **`OPEN` limitation line** (honest caveat, required by the deck's uncertainty rule): a cell cut by the tiling in *every* block has no real centroid anywhere, so it is **reported, not reconstructed** — absent from the cell table with a logged warning naming the count and the halo (`segment_mosaic.py:197-211`, `_unrecoverable` docstring `:77-116`). Threshold measured at exactly **2 × margin**; a 20 × 100 px bar across a seam at `margin = 20` returned two cells of 1400 px against a true 2000 px (`RESEARCH_NOTEBOOK.md`, 2026-07-20 entry, lines 618-628). At `margin = 128` that means cells longer than roughly **256 px**: round Huh7 unaffected, spindly pHDFs at risk.

**Layout**

Standard 13.333 × 7.5 in canvas. TITLE band top-left, `METHODS` right-aligned on the same baseline, `F29` in mono above it. BODY occupies y = 1.30–6.55 in. A **7 + 5 column split**.

**Panel A (left, x 0.55–7.50 in, ≈52 % of body area) — the geometry.** Reading order left→right.
- An INK 1.5 px rectangle = the whole mosaic, x 0.75–6.75 in, y 1.75–5.75 in, captioned above in ANNOTATION: `Stitched brightfield mosaic — W × H px: [PLACEHOLDER — presenter to supply]`.
- Inside it, a **3 × 2 grid of cores**, each exactly 2.00 × 2.00 in, hairline `RULE` borders, `PANEL` fill, no overlap, no gaps. Core ids `B1 B2 B3 / B4 B5 B6` in ANNOTATION at each core's top-left inner corner.
- The **read region of B2** (top-middle core) drawn as a dashed 1.5 px rectangle inset-extended 0.30 in beyond B2 on all four sides (into B1, B3, B5), fill `NEUTRAL-1` at 35 % opacity, drawn *beneath* the cell glyph so the cell stays crisp. A short dimension line with end ticks spans the 0.30 in strip on B2's left edge, labelled `halo (margin) = 128 px`.
- The **straddling cell** sits on the B1|B2 vertical seam at roughly y = 2.9 in: a near-circular Huh7 cell glyph, width 0.42 in, aspect 1.1, about 65 % of its body to the right of the seam. Its **centroid** is a 0.09 in filled disk with a 1 px `PAPER` halo ring and a 0.5 in hairline crosshair, positioned clearly to the *right* of the seam line.
- Immediately right of the cell, inside B2: a filled `KEEP` chip. Immediately left of the seam, inside B1: an outlined `drop` chip. Both at LABEL size.
- Beneath the mosaic rectangle, one line at LABEL size, the inequality in mono: `Keep if  cx0 ≤ x < cx1  and  cy0 ≤ y < cy1  —  exactly one core contains any point.`

**Panel B (right, x 7.80–12.78 in, ≈33 % of body area) — the numbers.** Reading order top→bottom.
- **Parameter table**, y 1.30–4.55 in: two columns (`Parameter` 1.9 in | `Value` 3.0 in), 7 rows, HEAD-weight column headers, LABEL-size cells, hairline `RULE` row separators only (no vertical rules, no zebra fill). Machine strings (`cyto3`, `center_of_mass`, `{id, x, y, area_px}`, `1024–6144 px`) in JetBrains Mono at the same pt size.
- **`✓ GUARD` badge + two-line assertion**, y 4.80–5.55 in.
- **`!` OPEN badge + two-line limitation**, y 5.60–5.95 in.
- Provenance line in ANNOTATION at the very bottom of Panel B: `segment_mosaic.py · targeting_segmentation.py`.

**LOCATOR INSET** bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y = 6.55 in. Active segment = the mosaic-segmentation stage (it runs on the stitched BF *before* the landmark calibration, per the button tooltip at `targeting_window.py:1228-1231`). Caption: `[PLACEHOLDER — presenter to supply] · REGISTER`.

**TAKEAWAY strip** from y = 6.65 in, 3 px left rule in `FIX` `#0F766E`.

**Color & style application**

- **Cores + mosaic**: `PANEL` `#F5F7FA` fill, `RULE` `#C7CDD6` 1 px hairlines; mosaic outline `INK` `#1F2937` 1.5 px. Non-semantic structure, so it lives on the neutral ladder — no hue.
- **Halo / read region**: `NEUTRAL-1` `#DDE1E7` fill at 35 %, `NEUTRAL-3` `#98A1AC` dashed 1.5 px outline (`4,3` dash). Dashed = "this region is read but not owned"; redundant with the fill so it survives greyscale.
- **Cell glyph**: the deck's standard cell motif — 2 px `CELL-EDGE` `#E8B10A` stroke, `BF` fill `#E9EBEE`. This is the one licensed use of amber, and it matches the app's own yellow Cellpose outlines.
- **Centroid marker**: filled `INK` `#1F2937` disk + `PAPER` ring + `INK-2` `#5B6572` crosshair. Deliberately **not** green — `RAMAN-532` is reserved for the laser and for Raman-derived quantities, and a centroid is neither, even though the app draws centroids green on screen.
- **`KEEP` chip**: `FIX` `#0F766E` filled rounded chip, white `✓`, word `KEEP` in ANNOTATION caps — the centroid-in-core rule *is* the guard that closes the duplicate-at-seam failure.
- **`drop` chip**: `PANEL` fill, 1 px `NEUTRAL-3` dotted outline, `✕` and the word `drop` in `INK-2`. A correct rejection is not a defect, so it must not be crimson. Fill state + dot pattern carry the distinction from `KEEP` without hue.
- **`✓ GUARD` badge**: standard fix badge geometry, `FIX` fill, white `✓`, word `GUARD` in ANNOTATION caps.
- **`!` OPEN badge**: standard problem-badge geometry but `PANEL` fill with a 1.5 px `PROBLEM` `#C0392B` outline, `!` in `PROBLEM` — the deck's `OPEN` (known, accepted, unfixed) state. This is crimson's only appearance in the figure and it is a badge, never a data mark.
- **Type**: TITLE 28/600, panel heads and table headers HEAD 20/600, table cells and in-graphic labels LABEL 16/500, dimension line, core ids, provenance and caveat text ANNOTATION 13/400 in `INK-2`. All machine strings in JetBrains Mono.
- Motifs reused verbatim: **cell glyph** (§6.1), **fix badge** (§6.9), **OPEN problem badge** (§6.9), **dimension line with unit**, **locator inset** (§5).

**Annotations & callouts**

- Title: `Tiled Cellpose: core, halo, and the centroid-in-core rule`
- Mosaic caption: `Stitched brightfield mosaic — W × H px: [PLACEHOLDER — presenter to supply]`
- Core ids: `B1` `B2` `B3` `B4` `B5` `B6`
- Halo label: `Read region = core + halo`
- Dimension line: `halo (margin) = 128 px`
- Cell chips: `✓ KEEP` · `✕ drop`
- Centroid label: `centroid (x, y) in mosaic px`
- Rule line: `Keep if  cx0 ≤ x < cx1  and  cy0 ≤ y < cy1  —  exactly one core contains any point.`
- Table header: `Parameter` | `Value`
- Table rows, verbatim:
  - `Halo (margin)` | `max(128, cell diameter) px`
  - `Cell diameter (px)` | `spinbox 0–400, default 0 = auto`
  - `Block size — chosen` | `GPU: √(free VRAM × 0.5 / 700 B per px) → ×512 → [1024, 6144] px; CPU: 3072 px`
  - `Block size — measured` | `run segmenter on a centre crop; halve on CUDA OOM; floor 1024 px`
  - `Segmenter` | `Cellpose v3 cyto3 / v4 cellpose-SAM; diameter=None when auto`
  - `Per-cell measurement` | `centroid = center_of_mass; area_px = bincount(labels)`
  - `Output` | `cell table {id, x, y, area_px} — no gigapixel label image`
- Guard badge: `✓ GUARD` + `In-module self-test: disjoint disks (r = 12 px) on 1000 × 1000 px, block = 512 px, halo = 64 px.` / `Every disk matched within 3 px; 0 duplicates across the x = 512 / y = 512 seams.`
- OPEN badge: `! OPEN` + `A cell longer than 2 × halo is cut in every block, so no block holds its true centroid.` / `It is reported with a logged warning, not reconstructed — absent from the cell table.`
- Provenance: `segment_mosaic.py · targeting_segmentation.py`
- Locator caption: `[PLACEHOLDER — presenter to supply] · REGISTER`
- Takeaway strip: `A cell is kept only by the block whose core holds its centroid, so a seam-straddling cell is counted exactly once.`

**Deliberately omitted**

- The three rejected fragment-reassembly heuristics (bbox intersection, bbox containment, windowed IoU) — a whole story of its own; it belongs in a Problems-section figure, not here.
- Progress reporting, the napari `thread_worker`, the sentinel yield and the synchronous fallback — threading is not what the takeaway depends on.
- `make_tile_reader` vs `make_array_reader` — how a block's pixels are fetched is orthogonal to the dedup rule.
- Per-cell outline extraction (`skimage.measure.find_contours`, `approximate_polygon`, tolerance 1.0) — display detail, not population definition.
- `cells_to_stage` and the pixel→stage landmark transform — that is the next figure's subject, not this one.

**Data / assets needed**

None for the graphic itself — fully schematic, and every number above is already verified against the repo. Two supply items for the presenter:
1. The real mosaic dimensions `W × H` in pixels for the caption (available in the session's stitch plan `plan["W"], plan["H"]`, or `bf.shape` for a single pre-stitched `.tiff`; see `src/raman/targeting/targeting_segmentation.py:272-277`).
2. The F19 stage number for the locator caption.
Optional, if the speaker wants a real rather than schematic seam: a 0.6 in brightfield crop centred on a seam with the Cellpose outline overlaid, screenshotted from Targeting Setup with "Show cell outlines" on. The derived count of disks actually placed by the self-test (8, from 10 candidate centres after the disjointness filter) is arithmetic from `segment_mosaic.py:438-445` and is deliberately kept out of the figure text.

**Prompt for a graphics AI**

Flat 13.333 × 7.5 in slide, white `#FFFFFF`, Inter, no shadows or 3D. Title top-left, 28 pt: "Tiled Cellpose: core, halo, and the centroid-in-core rule"; "METHODS" right-aligned, 13 pt. Left 55 %: a `#1F2937` rectangle divided into a 3 × 2 grid of equal, non-overlapping square cores, each `#F5F7FA` with 1 px `#C7CDD6` borders, labelled B1–B6 in 13 pt `#5B6572`. Around the top-middle core, a dashed 1.5 px `#98A1AC` rectangle extended uniformly outward over its neighbours, filled `#DDE1E7` at 35 %, labelled "Read region = core + halo", with a dimension line "halo (margin) = 128 px". Straddling the seam between the top-left and top-middle cores, one near-circular cell outline, 2 px amber `#E8B10A`, filled `#E9EBEE`, two-thirds on the right; its centroid a small `#1F2937` dot with a white ring, clearly right of the seam. Beside it a filled teal `#0F766E` chip "✓ KEEP"; left of the seam a grey dotted-outline chip "✕ drop". Below, 16 pt mono: "Keep if cx0 ≤ x < cx1 and cy0 ≤ y < cy1 — exactly one core contains any point." Right 33 %: a two-column table, horizontal hairlines only, headers "Parameter | Value", rows for halo, cell diameter, block size chosen, block size measured, segmenter, per-cell measurement, output. Beneath it a teal "✓ GUARD" badge: "Self-test: disks r = 12 px on 1000 × 1000 px, block 512, halo 64 — all matched within 3 px, 0 duplicates". Bottom: 3 px teal rule, then 20 pt semibold "A cell is kept only by the block whose core holds its centroid, so a seam-straddling cell is counted exactly once."

---

### F30 — Nuclei from label-free brightfield: one inference, two thresholds

**Section:** Methods · **Priority:** supporting · **Type:** layered decision diagram: BF → percentile normalize → overlapping tiles → probability map (max on overlaps) → two thresholds → per-cell status ladder

**Why this figure exists**

This workflow has no DAPI channel — the only image of the unstained sample is brightfield — so a slide that shows nuclear masks invites the immediate question "where did those come from?" The answer is a U-Net (aiSEGcell LitUnet) trained on brightfield→nucleus pairs, and the audience needs to see that provenance before any nuclear-vs-cytoplasm result is trusted. The second, sharper question is the methodological one: a single global threshold left roughly 37 % of cells with no nucleus at all (`docs/superpowers/specs/2026-07-06-nucleus-coverage-relaxed-retry-design.md:13-17`), and the fix was to threshold the *same* probability map a second time at 0.3, restricted to the footprint of the cell that came up empty. Without this figure a listener reasonably assumes the recovered nuclei were drawn, interpolated, or grown from the 0.5 mask — i.e. fabricated — and the whole nuclear analysis becomes suspect. With it, the recovery is visibly the model's own lower-confidence output, and the leftover `none` cells are visibly a status the operator can act on rather than a silent gap.

**The one takeaway**

*One inference, thresholded twice — globally at 0.5, then relaxed to 0.3 only inside cells that came up empty — so every cell carries an honest status: auto, relaxed, or none.*

**What it must show**

- **Input:** a single pre-stitched brightfield tiff, label-free, no fluorescence channel used. Source: `src/raman/imaging/nucleus_seg.py`, `segment_nuclei_prob(img, checkpoint, …)`.
- **Contrast step:** `normalize_bf` clips to the **p0.5–99.5** intensity percentiles then scales to uint8; a degenerate (flat) image returns all-zero instead of dividing by zero. Sweep winner: **cell recall 52 % → 63 %**. Sources: `src/raman/imaging/nucleus_seg.py:17-30`; `docs/superpowers/specs/2026-07-06-bf-nucleus-segmentation-design.md:16-18`.
- **Resolution:** run at **native resolution** — rescaling hurt recall in the sweep (`src/raman/imaging/nucleus_seg.py:171-183`).
- **Tiling:** `tile_coords(shape, tile=1024, overlap=128)` — interior tiles exactly **1024 × 1024 px**, consecutive tiles overlapping by **128 px**, last row/column shifted inward so no tile exceeds the image; each tile zero-padded up to a multiple of **32 px** for the U-Net and cropped back (`src/raman/imaging/nucleus_seg.py:33-57, 196-211`).
- **Overlap rule:** `stitch_prob` takes the **maximum** probability on overlaps (the boolean `stitch` takes the OR) — a nucleus predicted with higher confidence in either tile keeps that confidence (`src/raman/imaging/nucleus_seg.py:60-81`).
- **Output of inference:** one full-resolution float32 **nucleus probability map, 0–1** (transient; only the final boolean mask is kept).
- **Pass 1:** `mask = prob ≥ 0.5`. **Coverage check:** per cell footprint, is there ≥ 1 nucleus pixel? **Pass 2:** for cells with none, add `(prob ≥ 0.3) & (labels == cell)` — union into the mask. Statuses: **`auto` / `relaxed` / `none`** (`src/raman/imaging/nucleus_seg.py:223-258`; called with `hi=0.5, lo=0.3` at `src/raman/targeting/targeting_segmentation.py:649-650`).
- **Cell footprints** come from the existing cell segmentation label map (`_ensure_blank_labels`, `src/raman/targeting/targeting_segmentation.py:22-39`); background = 0.
- **Operator readout, literal format string** (`src/raman/targeting/targeting_segmentation.py:664-681`): `"N of M cells have a nucleus (R via relaxed retry); K have none."` plus `"X % of the BF is nuclear."` — **actual N/M/R/K/X for the shown well: [PLACEHOLDER — presenter to supply]**.
- **`none` is actionable:** the "Exclude cells with no nucleus" button sets `excluded = True`, `excl_reason = "no_nucleus"` on every such cell (`src/raman/targeting/targeting_gating.py:400-424`), which drops their Raman from all downstream analysis.
- **Provenance footnote:** aiSEGcell LitUnet U-Net, brightfield→nucleus (Schroeder lab, PLOS Comput Biol 2024); generalist models (SAM/µSAM, stock Cellpose) return whole cells, not nuclei (`docs/superpowers/specs/2026-07-06-bf-nucleus-segmentation-design.md:9-19`). Checkpoint `best-f1-epoch377-step239651.ckpt`, ≈ 158 MB.
- **Fourth status footnote:** a `manual` status exists but only after a hand-edit of the mask (`status_from_mask`, `src/raman/imaging/nucleus_seg.py:261-309`) — it is not produced by this run.

**Layout**

16:9, 13.333 × 7.5 in. Title band, body 1.30–6.55 in, takeaway strip from 6.65 in, per the grid.

Body splits **7 + 5**.

**Panel A — "One inference" (left, columns 1–7, ≈ 7.0 in wide, full body height).** A single left-to-right rail of four stages at the top two-thirds of the panel, each stage 1.4 in wide with 0.30 in dataflow arrows between:

1. **BF crop** — a 1.30 × 1.30 in raster crop of the real brightfield tiff, 1 px `RULE` border. Caption beneath in ANNOTATION: `Brightfield (single stitched tiff)`.
2. **Normalize chip** — a plain `PANEL` rectangle, 1.10 × 0.55 in, mono LABEL text `normalize_bf` and beneath it ANNOTATION `clip p0.5–99.5 → uint8`.
3. **Tiles** — the same crop repeated at 1.30 × 1.30 in with a 2 × 2 tile grid drawn over it in 1 px `RULE`; the overlap strip between tiles is shown as a 128 px-equivalent band filled `NEUTRAL-1` at 40 %. Two dimension lines in `INK-2`: `1024 px` across one tile, `128 px` across the overlap band. Beneath, ANNOTATION: `pad to ×32 for the U-Net, crop back`.
4. **Probability map** — the same field at 1.30 × 1.30 in rendered in **viridis**, with a horizontal colourbar 1.30 × 0.16 in directly beneath it, ticks at `0` and `1`, label `Nucleus probability (fraction, 0–1)`.

Directly under stage 3→4, one short leader line in `INK-2` to the words `overlaps: max probability, not average`.

Bottom band of Panel A (≈ 1.0 in tall): one ANNOTATION provenance line and, at its left, the motivating number set as its own LABEL-weight line: `Best single threshold: ~37 % of cells got no nucleus`.

**Panel B — "Two thresholds, three statuses" (right, columns 8–12, ≈ 4.4 in wide).** Reading top→bottom. One dataflow arrow enters from Panel A's probability map labelled `prob (0–1)`.

- **Gate 1** — `GATE` diamond, 0.55 in across: `≥1 pixel prob ≥ 0.5 in this cell?` Pass arm exits right → **row 1**. Reject arm exits down → Gate 2.
- **Gate 2** — same geometry: `≥1 pixel prob ≥ 0.3 inside this cell's footprint?` Pass arm right → **row 2**. Reject arm down → **row 3**.
- **Status ladder** — three rows stacked at the right of Panel B, each 1.10 in tall: a 0.42 in cell glyph on the left, the status word in LABEL caps beside it, and one ANNOTATION line of consequence. Rows in order: `AUTO`, `RELAXED`, `NONE`.

**Locator inset** bottom-right, 2.60 × 0.52 in, 18-segment rail, active run in the **PLAN** phase. Caption `S__ · PLAN` — **exact stage index [PLACEHOLDER — presenter to supply] once the S1–S18 rail in F19 is fixed.**

Canvas share: Panel A ≈ 55 %, Panel B ≈ 33 %, title + takeaway + locator ≈ 12 %.

**Color & style application**

- `BF` `#8C9196` stroke / `#E9EBEE` fill — the brightfield crops and the cell-glyph fill; the raster crops keep their true appearance and take a 1 px `RULE` `#C7CDD6` border.
- **viridis** — the probability map and its colourbar only (a licensed continuous ramp: probability). No other gradient anywhere.
- `NUCLEUS` `#00A6C0` — the nucleus glyph in ladder rows 1 and 2, and nothing else. **Row 1 (`AUTO`)**: 1.5 px **solid** cyan ellipse, 18 % cyan tint fill. **Row 2 (`RELAXED`)**: identical ellipse but **dashed 4,3** stroke and 10 % tint fill — line style carries the distinction so the two survive greyscale.
- `CELL-EDGE` `#E8B10A` — 2 px closed outline on all three cell glyphs, and on the small footprint outline drawn beside Gate 2 to show that pass 2 is clipped to one cell. Never a fill.
- `GATE` — `INK` `#1F2937` outline diamond, `PANEL` `#F5F7FA` fill. Pass arms: 2 px solid `INK` causality arrows labelled `PASS`. Reject arms: 2 px dashed `PROBLEM` `#C0392B` arrows exiting downward, per the gate motif.
- `EXCLUDED` `#98A1AC` + 45° hatch + `✕` — **row 3 only**: the cell glyph is filled with the hatch and carries the ✕; it holds no nucleus glyph at all (emptiness is the encoding).
- `FIX` `#0F766E` — one filled chip with a white `✓` on row 3 reading `GUARD excl_reason=no_nucleus`. It is the only teal object in the figure, so it cannot be confused with `NUCLEUS` cyan.
- `INK` / `INK-2` / `RULE` / `NEUTRAL-1` — type, dimension lines, tile grid, overlap band. Dataflow arrows are 2 px `INK-2` with open 30° V-heads and a mono payload label; causality arrows out of the gates are 2 px `INK` with solid triangular heads.
- Takeaway strip left rule: 3 px `NUCLEUS` `#00A6C0` (nucleus recovery is the figure's subject).
- Motifs reused: **cell glyph** (Huh7 near-circular, aspect ≈ 1.1), **nucleus glyph**, **gate/reject diamond**, **dataflow vs causality arrows**, **fix badge**.

**Annotations & callouts**

- Title: `Nuclei from label-free brightfield: one inference, two thresholds`
- Section tag (right, ANNOTATION caps): `METHODS` · Figure ID: `F30`
- Panel A heading: `A  One inference`
- Panel B heading: `B  Two thresholds, three statuses`
- Stage captions: `Brightfield (single stitched tiff)` · `normalize_bf` / `clip p0.5–99.5 → uint8` · `Tiles 1024 px, overlap 128 px` / `pad to ×32 for the U-Net, crop back` · `Nucleus probability (fraction, 0–1)`
- Dimension lines: `1024 px`, `128 px`
- Overlap callout: `overlaps: max probability, not average`
- Motivating line: `Best single threshold: ~37 % of cells got no nucleus`
- Arrow payload into Panel B: `prob (0–1)`
- Gate 1: `≥1 pixel prob ≥ 0.5 in this cell?` — pass `PASS`, reject `REJECT → retry inside this cell only`
- Gate 2: `≥1 pixel prob ≥ 0.3 inside this cell's footprint?` — pass `PASS`, reject `REJECT`
- Row 1: `AUTO` / `found at 0.5 — the primary mask`
- Row 2: `RELAXED` / `the model's own lower-confidence pixels, clipped to this cell — nothing invented`
- Row 3: `NONE` / `no nuclear signal even at 0.3 — flagged, not filled` + chip `✓ GUARD excl_reason=no_nucleus`
- Operator readout, mono ANNOTATION, under the ladder: `"N of M cells have a nucleus (R via relaxed retry); K have none."` then `[PLACEHOLDER — presenter to supply]` in `INK-2`
- Provenance footnote (ANNOTATION, `INK-2`): `aiSEGcell LitUnet, brightfield→nucleus (Schroeder lab, 2024); checkpoint best-f1-epoch377-step239651.ckpt (≈158 MB). Native resolution — rescaling hurt recall. Contrast sweep: cell recall 52 % → 63 %.`
- Second footnote (ANNOTATION, `INK-2`): `A fourth status, manual, arises only from a hand-edited mask.`
- Locator caption: `S__ · PLAN` `[PLACEHOLDER — presenter to supply]`
- Takeaway strip: `One probability map, thresholded twice — 0.5 everywhere, 0.3 only inside empty cells — so every cell is auto, relaxed, or honestly none.`

**Deliberately omitted**

- The checkpoint download mechanics (`.part` sibling, `CHECKPOINT_MIN_BYTES = 100_000_000`) — engineering hygiene, not the methodological claim.
- The optional-dependency guard (`aisegcell_available()` via `importlib.util.find_spec`, disabled button) — belongs in a Software figure.
- Device selection (CUDA vs CPU) and the worker-thread/progress-dialog plumbing — no bearing on the numbers.
- The `manual` status path and the per-nucleus draw/redraw/delete editor — a separate feature, footnoted in one line only.
- Downstream nuclear-vs-cytoplasm statistics and the point-labelling step — that is the consumer of this mask, not this figure.

**Data / assets needed**

- One brightfield crop from the real stitched tiff for stages 1 and 3 (same field), exported at ≥ 300 ppi PNG at 1.30 in placed size. Presenter to supply from a loaded session's `bf_img`.
- The matching **viridis-rendered probability map** crop of the same field, exported from `raman.imaging.nucleus_seg.segment_nuclei_prob`. If not exportable in time, this panel may be drawn schematically — in which case it must carry `SCHEMATIC — NOT MEASURED` in ANNOTATION `INK-2` plus a dashed stroke, per the visual system.
- The real operator readout numbers `N / M / R / K` and `% of the BF is nuclear` for the shown well, read off the Targeting Setup status line (`src/raman/targeting/targeting_segmentation.py:664-681`) — otherwise the `[PLACEHOLDER — presenter to supply]` string is drawn literally.
- Optional reference for realistic mask appearance: `docs/audit/2026-07-19-nucleus-mask-audit.png`.
- Everything else (glyphs, gates, ladder, thresholds, tile geometry) is schematic and needs no export.

**Prompt for a graphics AI**

Draw a flat, 16:9 (13.333 × 7.5 in) scientific slide, white `#FFFFFF`, Inter type, no shadows or 3D. Top-left title `Nuclei from label-free brightfield: one inference, two thresholds`; top-right `F30` above `METHODS` in grey `#5B6572`. Body splits 7 + 5. Left panel `A One inference`: a left-to-right rail — a square greyscale brightfield crop (1 px `#C7CDD6` border), arrow to a plain box reading `normalize_bf` / `clip p0.5–99.5 → uint8`, arrow to the same crop overlaid with a 2 × 2 grid and a shaded overlap band, dimension lines `1024 px` and `128 px`, arrow to a viridis-coloured probability image with a horizontal colourbar labelled `Nucleus probability (fraction, 0–1)`, ticks 0 and 1. Small note: `overlaps: max probability, not average`. Right panel `B Two thresholds, three statuses`: two outlined diamonds stacked vertically — `≥1 pixel prob ≥ 0.5 in this cell?` then `≥1 pixel prob ≥ 0.3 inside this cell's footprint?`; solid dark `PASS` arrows exit right, dashed crimson `#C0392B` reject arrows exit down. Three rows of round cell glyphs outlined 2 px amber `#E8B10A`: `AUTO` with a solid cyan `#00A6C0` nucleus ellipse, `RELAXED` with a dashed cyan ellipse, `NONE` grey-hatched `#98A1AC` with an `✕` and a teal `#0F766E` chip `✓ GUARD excl_reason=no_nucleus`. Bottom strip: `One probability map, thresholded twice — 0.5 everywhere, 0.3 only inside empty cells — so every cell is auto, relaxed, or honestly none.`

---

> **REVISION: MERGE→F04** — Same physical fact in two sections. F04 keeps it because it also carries the honest weak link (the prediction is indirect). Critic 1 is right both are assertions not measurements - G11 is now where it becomes checkable.

### F31 — The stain and the Raman window do not overlap

**Section:** Methods · **Priority:** core · **Type:** annotated wavelength axis: dye ex/em bands, the 532 nm laser line, and the shaded collected Raman Stokes window

**Why this figure exists**

Every audience for a virtual-staining talk asks the same question within the first five minutes: *doesn't the dye leak into the Raman you are trying to predict it from?* If the answer is yes, the whole platform is circular — the model would be reading the label off the spectrum rather than predicting it from cell chemistry. This project answered that question wrong once and formally retracted it in the lab notebook on 2026-07-05 (`RESEARCH_NOTEBOOK.md:9646`, "Correction: the Live/Dead stain does NOT confound the 532 nm Raman"), so it is worth showing on an axis rather than asserting in passing. The retraction also unlocked a downstream methods decision the audience will meet again in the Statistics section: with no stain-imposed fluorescence baseline on the raw spectra, the permutation test is reported on RAW **and** PREPROCESSED arms as co-primary (`src/raman/analysis/group_stats.py:20-25`; `RESEARCH_NOTEBOOK.md:9595`). Without this figure the speaker spends two minutes of arm-waving and still leaves the doubt in the room.

**The one takeaway**

*The label is excited and emitted outside the collected Raman window, so the fluorescence ground truth is physically independent, not circular.*

**What it must show**

- **One wavelength axis, 330–660 nm**, title `Wavelength (nm)`. Ticks: 350, 400, 450, 500, 550, 600, 650, plus a separately coloured labelled tick at **532**.
- **The dye excitation band, ≈ 350 nm** — Thermo Fisher LIVE/DEAD Fixable Blue, UV-excited. Source: `RESEARCH_NOTEBOOK.md:9646-9655`. Peak position is vendor-stated; **band width is not measured** — draw as a schematic shape, flag it.
- **The dye emission band, ≈ 450 nm** — same source. Again peak-only; width schematic.
- **The 532 nm laser line**, drawn as a single vertical rule with the label `532 nm excitation (only laser used)`. Source: `configs/config.yaml:23` (`laser_nm: 532`), and the project uses 532 nm exclusively.
- **The collected Stokes window, shaded: 543 → 637 nm.** This is **DERIVED ARITHMETIC**, not a measured passband. It is the analysis crop `crop_range: [370.0, 3100.0]` cm⁻¹ (`configs/config.yaml:59-60`) mapped through 532 nm excitation via λ(nm) = 1 / (1/532 − Δν̃ / 10⁷): 370 cm⁻¹ → 542.7 nm; 3100 cm⁻¹ → 637.1 nm. The label must say `DERIVED`.
- **A secondary axis in `Raman shift at 532 nm excitation (cm⁻¹)`** running along the top edge of the shaded window only, with ticks at 370 (542.7 nm), 1000 (561.9 nm), 2000 (595.3 nm), 3100 (637.1 nm). Positions computed with the same formula; the spacing is deliberately non-uniform because the mapping is non-linear.
- **The gap**: a dimension line from 450 nm to 542.7 nm labelled `≈ 90 nm — no overlap`. Derived from the two endpoints above.
- **The retracted claim and its consequence**, as a two-chip ledger: the struck-out sentence `"the dye fluoresces at 532 nm"` marked RETRACTED, causing `RAW and PREPROCESSED reported CO-PRIMARY`.
- **An honesty footnote**: the peaks are vendor-stated, not measured on this instrument, and the separation is listed as an asserted-not-confirmed domain constant awaiting sign-off (`docs/superpowers/planning-gaps-and-decisions.md:143`, gap 29).
- **No y-axis at all.** Band heights carry no meaning and must be stated as such.
- Not verifiable in the repo and therefore **not to be drawn**: the actual FL filter cube bandpasses, the spectrograph's physical detector range, dye quantum yield, or any measured emission spectrum. If the presenter wants a real dye curve, see *Data / assets needed*.

**Layout**

Canvas 13.333 × 7.5 in. Title band 0.45–1.20 in: `The stain and the Raman window do not overlap` at TITLE (28 pt/600), left-aligned at x = 0.55; `METHODS` right-aligned in ANNOTATION caps `INK-2` on the same baseline; `F31` in ANNOTATION mono `INK-2` directly above it at the right margin. Body 1.30–6.55 in. Two stacked regions, no panel letters (it is one graphic plus a caption ledger — do not label them A/B).

**Region 1 — the spectral axis (full 12 columns, x 0.55–12.78, y 1.30–5.05, ≈ 72 % of the body).** `PANEL` fill, 1 px `RULE` border. Plot area x 1.00–12.35, so 330 nm sits at x = 1.00 and 660 nm at x = 12.35 (linear, 34.4 px/in ≈ 0.0344 in per nm). The **baseline axis rule** runs at y = 4.30 with tick labels beneath at y = 4.50 (ANNOTATION) and the axis title `Wavelength (nm)` centred at y = 4.80 (LABEL).

Working upward from that baseline:
- **Shaded Stokes window**: rectangle from x(542.7 nm) = 8.32 in to x(637.1 nm) = 11.57 in, from y = 4.30 up to y = 2.55.
- **Secondary cm⁻¹ axis**: a 1 px rule along the top edge of that rectangle (y = 2.55) spanning exactly the same x range, ticks pointing up 0.06 in at 370 / 1000 / 2000 / 3100 cm⁻¹ (x = 8.32, 8.98, 10.13, 11.57 in), labels above at y = 2.38, axis title `Raman shift at 532 nm excitation (cm⁻¹)` centred at y = 2.15 (LABEL).
- **532 nm laser line**: 2.5 px vertical rule at x(532) = 7.95 in, from y = 4.30 up to y = 2.05, i.e. deliberately taller than the window so it reads as the origin of it. Its label sits at the top, right-aligned into the window: `532 nm excitation` / `(only laser used)`.
- **Dye emission band**: centred at x(450) = 5.13 in, a smooth symmetric band shape rising from the baseline to y = 2.95, half-width drawn ≈ 0.55 in (arbitrary, declared).
- **Dye excitation band**: centred at x(350) = 1.69 in, same shape rising to y = 3.15, half-width ≈ 0.50 in.
- **Gap dimension line**: horizontal, y = 3.60, from x = 5.13 (450 nm) to x = 8.32 (542.7 nm), thin arrowheads both ends, label centred above it.
- **Schematic disclaimer** in ANNOTATION `INK-2` at the top-left of the plot area (x = 1.05, y = 1.55).
- **The derivation formula** in ANNOTATION mono, bottom-right inside the plot area (x = 9.6, y = 3.95), immediately under the window it produced.

Reading order is left→right along the axis: dye excitation, dye emission, the gap arrow, the laser line, the shaded window.

**Region 2 — the ledger row (x 0.55–9.55, y 5.30–6.10, ≈ 15 % of the body).** No panel fill. Two chips on one baseline joined by a causality arrow: retraction chip at x 0.55–4.35, arrow 4.45–5.05, consequence chip at x 5.15–9.55. Beneath both, at y = 6.20–6.45, the one-line honesty footnote in ANNOTATION `INK-2`, preceded by a 0.20 in OPEN badge.

**Locator inset**, bottom-right, 2.60 × 0.52 in, right edge on the right margin (x = 10.18–12.78), bottom edge at y = 6.55. Standard 18-segment rail, inactive `NEUTRAL-1` `#DDE1E7`, active run filled `SOFTWARE` `#46618C` with a 1 px `INK` outline; the active run spans the staining bench step through Raman collection. Caption in ANNOTATION: `[PLACEHOLDER — presenter to supply] · BENCH–ACQUIRE` (stage numbers come from the F19 master rail, which is not in the repo).

**Takeaway strip**, full width from y = 6.65 in, height 0.45 in: 3 px left rule in `FIX` `#0F766E`, then the takeaway sentence in HEAD (20 pt/600) `INK`.

**Color & style application**

- `FL1` `#2E74D9` — both dye bands, and nothing else. Redundant encoding distinguishes them: **excitation** = no fill, 1.5 px `FL1` **dashed** outline (light going *in* is not emitted light); **emission** = `FL1` at 35 % tint fill with a 1.5 px solid `FL1` border. Both directly labelled in `FL1`.
- `RAMAN-532` `#17A81A` — the 532 nm laser rule (2.5 px solid), the `532` axis tick label, the shaded Stokes window (`RAMAN-532` at 14 % tint fill, 1.5 px solid `RAMAN-532` top edge only — the left/right edges are hairline `RULE` so the window does not read as a closed box), and the secondary cm⁻¹ axis. Nothing else.
- `PROBLEM` `#C0392B` — the retraction chip badge only (0.26 in filled rounded square, white `!`) and the strike-through rule across the retracted sentence. It never touches the axis graphic, so it can never be mistaken for a sibling of the green window (deuteranopia rule).
- `FIX` `#0F766E` — the consequence chip (filled rounded chip, white `✓`, word `FIXED`) and the takeaway strip's left rule.
- `INK` `#1F2937` — axis rules, tick marks, type, and the single causality arrow between the two chips (2 px, solid filled triangular head).
- `INK-2` `#5B6572` — tick labels, units, the gap dimension line and its arrowheads, the schematic disclaimer, the derivation formula, the footnote.
- `PANEL` `#F5F7FA` on `PAPER` `#FFFFFF`, `RULE` `#C7CDD6` hairlines; OPEN badge = `PANEL` fill with a 1.5 px `PROBLEM` outline and a `PROBLEM` `!`.
- Motifs reused: **problem badge** (§6.8) on the retraction, **fix badge** (§6.9) on the consequence, **causality arrow** (§6.7) between them, **dimension line** for the gap, **locator inset** (§5). No cell glyph, no laser-spot glyph — this figure is optics, not geometry.
- Type: Inter throughout; the derivation formula and the two repo filenames in JetBrains Mono at ANNOTATION size. Dark variant swaps to `#12161B` / `#1B2129` / `#EDEFF2` / `#A6AEB8` with `RAMAN-532` → `#3FD13F`, `FL1` → `#5B9BF5`, `PROBLEM` → `#E8695B`, `FIX` → `#31A79D`; dash patterns, tints and layout identical.

**Annotations & callouts**

- Title: `The stain and the Raman window do not overlap`
- Section tag / ID: `METHODS` · `F31`
- Axis title: `Wavelength (nm)`
- Axis ticks: `350` `400` `450` `500` `550` `600` `650`, plus `532` in `RAMAN-532`
- Secondary axis title: `Raman shift at 532 nm excitation (cm⁻¹)`
- Secondary ticks: `370` `1000` `2000` `3100`
- Excitation band: `Fixable Blue excitation` / `≈ 350 nm (UV)`
- Emission band: `Fixable Blue emission` / `≈ 450 nm`
- Laser line: `532 nm excitation` / `(only laser used)`
- Window callout, two lines centred over the shaded band: `Collected Stokes window 543–637 nm` / `DERIVED from crop 370–3100 cm⁻¹ — not a measured passband`
- Gap dimension line: `≈ 90 nm — no overlap`
- Schematic disclaimer: `SCHEMATIC — NOT MEASURED: band shapes and widths. Peaks are vendor-stated. No y-axis — heights are arbitrary.`
- Formula: `λ (nm) = 1 / (1/532 − Δν̃ / 10⁷)`
- Retraction chip: badge `!` + `"the dye fluoresces at 532 nm"` (struck through) + second line `RETRACTED 2026-07-05 · RESEARCH_NOTEBOOK.md`
- Causality arrow verb: `so the raw arm carries no stain artifact`
- Consequence chip: badge `✓` + `FIXED` + `RAW and PREPROCESSED reported CO-PRIMARY` + second line `group_stats.py`
- Footnote (OPEN badge + one line): `Peaks vendor-stated, not measured on this instrument — listed as an asserted-not-confirmed domain constant (planning-gaps-and-decisions.md, gap 29). Window arithmetic from configs/config.yaml: laser_nm 532, crop_range [370.0, 3100.0].`
- Takeaway strip: `The label is excited and emitted outside the collected Raman window, so the fluorescence ground truth is physically independent, not circular.`

**Deliberately omitted**

- The anti-Stokes side of the spectrum — never collected here, and drawing it doubles the axis for no claim.
- Filter-cube bandpasses and dichroic edges — not recorded anywhere in the repo, so any drawn value would be invented.
- The spectrograph's physical detector range and the 1024 native channels — the figure is about the analysis window, and the extra axis would compete with the crop.
- A y-axis of normalised intensity — it would imply the dye bands are measured curves, which they are not.
- A second fluorescence channel (`FL2`) — the multiplex is the platform's promise, but this figure answers one question about one dye.
- A legend — five objects, all directly labelled in their own colour.

**Data / assets needed**

Fully derivable from the repo; **no new measurement required**. Verified inputs: `configs/config.yaml:23` (`laser_nm: 532`) and `configs/config.yaml:59-60` (`crop_range: [370.0, 3100.0]`, `crop_enabled: true`); `RESEARCH_NOTEBOOK.md:9646` (the correction entry naming Thermo Fisher LIVE/DEAD Fixable Blue, ≈ 350 nm excitation / ≈ 450 nm emission); `RESEARCH_NOTEBOOK.md:9595` and `src/raman/analysis/group_stats.py:20-25` (RAW + PREPROCESSED co-primary); `docs/superpowers/planning-gaps-and-decisions.md:143` (gap 29, asserted-not-confirmed). **Optional upgrade the presenter may supply:** the vendor's published Fixable Blue excitation/emission curves (Thermo Fisher Spectra Viewer export, CSV of normalised intensity vs nm) to replace the two schematic band shapes with real ones — if supplied, delete the `SCHEMATIC — NOT MEASURED` line and add the source in the footnote. Everything else: none, fully schematic.

**Prompt for a graphics AI**

Draw a flat, 16:9 (13.333 × 7.5 in) scientific slide on white `#FFFFFF`, Inter typeface, no 3D, no shadows, no gradients. Title top-left, 28 pt semibold `#1F2937`: "The stain and the Raman window do not overlap"; `METHODS` and `F31` small, right-aligned, `#5B6572`. Main graphic: one light-grey `#F5F7FA` panel holding a single horizontal wavelength axis from 330 to 660 nm, axis line and ticks `#1F2937`, title "Wavelength (nm)", ticks 350/400/450/500/550/600/650 plus a green `#17A81A` tick "532". Above 543–637 nm draw a translucent green `#17A81A` 14 %-tint band (the collected Raman Stokes window) with a solid green top edge carrying a second axis "Raman shift at 532 nm excitation (cm⁻¹)" ticked at 370, 1000, 2000, 3100. A solid 2.5 px green vertical line at 532 nm labelled "532 nm excitation (only laser used)". Two blue `#2E74D9` band shapes at 350 nm (dashed outline, unfilled, "Fixable Blue excitation ≈ 350 nm (UV)") and 450 nm (35 %-tint fill, "Fixable Blue emission ≈ 450 nm"). A grey `#5B6572` double-arrow between 450 and 543 nm labelled "≈ 90 nm — no overlap". Below, one crimson `#C0392B` badge with a struck-through quote "the dye fluoresces at 532 nm", an arrow, and a teal `#0F766E` chip "RAW and PREPROCESSED reported CO-PRIMARY". Bottom strip: 3 px teal rule plus the sentence "The label is excited and emitted outside the collected Raman window, so the fluorescence ground truth is physically independent, not circular."

---

> **REVISION: MERGE→G03** — The definition of the per-cell FL scalar and the fact that nothing validates it must be one object; separated, F32 reads as settled method.

### F32 — One number: how a per-cell fluorescence readout is computed

**Section:** Methods · **Priority:** core · **Type:** left-to-right pipeline schematic with a zoomed pixel-grid inset showing the pixel-centre-in-polygon rule, and a dimension-equality gate drawn on the input

**Why this figure exists**
Every quantitative claim in this platform ultimately rests on one scalar per cell: the fluorescence readout that is simultaneously the machine-learning target, the axis the Explore gate slides along, and the sort key that decides which cells get exported to the WITec. A reviewer's first two questions are always "what exactly is your fluorescence intensity?" and "how did you align the fluorescence to the brightfield?", and in this repo the answer is spread across three places — a loader (`as_channel_stack` / `collapse_single_stain`), a rasterizer (`cell_mean_intensity`) and an optional corrector (`estimate_flatfield` / `correct_readouts`) — so nobody, including the author, can recite it from memory. The frame question is the sharper one: the live app fits **no** registration at all. It refuses any fluorescence image whose pixel dimensions differ from the brightfield and offers exactly one orientation control, a 90° rotate. That is a *stronger* guarantee than a fitted alignment and it currently goes unsaid, so audiences assume a warp exists and mentally discount the result. Without this figure the talk has to defend an imaginary registration error budget instead of pointing at a `ValueError`.

**The one takeaway**
*A cell's fluorescence is the plain arithmetic mean of the fluorescence plane over pixels whose centres fall inside its outline — computed on the brightfield's own pixel grid, never on a fitted alignment.*

**What it must show**

- **Input:** one fluorescence tiff read by `tifffile.imread`, normalised to channels-first `(N, H, W)` by `as_channel_stack`; the channel axis is identified by elimination against the brightfield spatial dims, and a 2-D input becomes `(1, H, W)`. Source: `src/raman/imaging/fl_channels.py:9–30`.
- **Single-stain collapse:** a multi-plane / RGB tiff is collapsed to `(1, H, W)` by a **per-pixel MAX projection** across planes, dtype preserved. Mean and perceptual luminance were explicitly rejected — luminance would weight a blue Hoechst at 0.114. Real motivating case, measured: per-plane peaks ≈ **`[8, 8, 255]`** for one RGB-exported nuclear stain. Sources: `fl_channels.py:33–47`; `RESEARCH_NOTEBOOK.md:11552–11591` (peaks at :11557).
- **The gate (drawn on the input, not hidden in text):** `validate_fl_dims` raises `ValueError` unless FL `(H, W)` **equals** BF `(H, W)`; message ends "*they must be the same field of view*". The app logs it in red as `FL rejected: …`. Source: `fl_channels.py:50–58`; `targeting_display.py:519–534, 539–560`.
- **The only orientation adjustment:** `rotate_stack(stack, k)` = `np.rot90` by k·90° on axes `(1, 2)`, wired to the button labelled **"Rotate Fluorescence Image 90°"**. No scale, no translation, no shear, no fitted transform anywhere in this path. Sources: `fl_channels.py:60–63`; `targeting_window.py:1938`; `targeting_display.py:505–537`.
- **The statistic (the hero inset):** `cell_mean_intensity(outline, image)` takes the outline polygon's bbox, builds an **integer pixel-centre grid** with `np.meshgrid(np.arange(x0,x1), np.arange(y0,y1))`, tests it with `matplotlib.path.Path.contains_points`, and returns `vals.mean()`. Returns **NaN** if the bbox is empty; a NaN readout is later mapped to group `None` and drops out of gating. Source: `fl_channels.py:66–83`, `:208–221`.
- **The outline itself:** the Cellpose label's largest boundary contour from `skimage.measure.find_contours(..., 0.5)`, simplified by `approximate_polygon(tolerance=1.0)` px, in global brightfield pixel coordinates. Source: `src/raman/imaging/segment_mosaic.py:119–140`, called with `outlines=True` from `targeting_segmentation.py:343, 414`.
- **The unit test that pins the rule exactly:** `test_cell_mean_intensity_picks_inside_pixels` — a 4 × 4 block of value 100 at `img[6:10, 6:10]`, an outline `[[5.5,5.5],[9.5,5.5],[9.5,9.5],[5.5,9.5]]`, asserts the result is exactly **100.0**. Source: `src/raman/imaging/test_fl_channels.py:79–84` (55 tests in that file).
- **What is stored:** `c["fl"][cid]` = the active (possibly corrected) value; `c["fl_raw"][cid]` = the always-preserved raw value; `cid` is the plane index as a decimal string. Sources: `targeting_segmentation.py:508–516`; `fl_channels.py:315–321`.
- **The optional corrector, shown as clearly secondary:** when "Apply Flatfield Correction" is ticked (**off by default** — the checkbox is never `setChecked(True)`), each cell's mean is **divided** by the normalised illumination field evaluated at that cell's **centroid**, clamped at `floor=0.2`; multiplicative only, no offset subtraction; the raw value is never discarded and provenance `{"applied", "method"}` is recorded per channel. UI method default is **"Smooth Polynomial"**; the library default is `method="local"`. Sources: `fl_channels.py:453–503`; `targeting_window.py:1960–1972`; `targeting_segmentation.py:495–519`.
- **Unit of the number:** camera counts, dtype preserved from the source tiff (8-bit if RGB-exported, 16-bit if raw grayscale — the notebook recommends the latter). Any concrete example value must be drawn as `[PLACEHOLDER — presenter to supply]`.
- **Physical pixel size:** session-dependent in the live app (`um_per_px` is user/calibration-set, `app_state.py:225`) → `[PLACEHOLDER — presenter to supply]` if a µm scale bar is wanted on the inset.

**Layout**

Standard canvas 13.333 × 7.5 in. TITLE band at top-left, `METHODS` right-aligned on the same baseline, `F32` in ANNOTATION mono above it. Body occupies y = 1.30–6.55 in. One panel, no panel borders — the chain reads by position. Eight primary objects, no more.

**Row 1 — the chain (y 1.30 → 3.30, reading strictly left→right).**
1. *Input node* (cols 1–2, x 0.55–1.92). Three offset 0.30 in fluorescence-tile squares (the multi-plane tiff) converging with a dataflow arrow into a single tile. Arrow payload label `max over planes`.
2. *Gate* (cols 3–4, centred x ≈ 3.15). A 0.55 in `GATE` diamond. **PASS** arm exits right as a solid causality arrow into node 3. **REJECT** arm exits straight down as a 2 px dashed `PROBLEM` arrow with a `✕` at its midpoint, landing in the bottom-left consequence chip.
3. *Shared-frame node* (cols 5–8, x ≈ 3.90–7.20). Two 1.15 in squares stacked with a 0.10 in vertical gap and perfectly aligned edges: upper = brightfield, lower = fluorescence. The **same** cell glyph, at the **same** position in both. A 1 px `INK-2` dimension bracket spans both left edges, labelled `identical pixel grid (H × W px)`. A short leader drops from this node's bottom edge into the inset below.

**Row 2 — evidence and result (y 3.60 → 5.85).**
4. *Reject consequence* (cols 1–3, x 0.55–3.06, top y 3.60). A `PROBLEM` badge + two ANNOTATION lines, then a small chip for the rotate control directly beneath.
5. *THE HERO INSET* (cols 4–9, x ≈ 3.30–8.30, y 3.60–5.85). A `PANEL`-filled rectangle, 1 px `RULE` border. Inside: a **12 × 6 grid of square pixels**, cell size ≈ 0.34 in, hairline `RULE` borders. Each pixel carries a 0.05 in **centre dot**. One closed, slightly irregular near-circular (Huh7) polygon, 2 px `CELL-EDGE`, drawn *over* the grid so it deliberately slices through boundary pixels. Centre dots **inside** the polygon = filled `FL1` disks; centre dots **outside** = open rings, 1 px `NEUTRAL-3`, no fill. Two boundary pixels are circled with a 1 px `INK-2` hairline and given leader callouts — one mostly-outside pixel whose centre is inside, one mostly-inside pixel whose centre is outside. A `FIX` "✓ GUARD" badge sits at the inset's bottom-right with the test name.
6. *Result column* (cols 10–12, x ≈ 8.60–12.78, y 3.60–5.85). Top: the rule as one line of type. Below it, a single 2.2 × 0.55 in number chip, `PANEL` fill, 1.5 px `FL1` left accent bar, containing the key in mono and the placeholder value at LABEL weight 500. Directly beneath, a 1 px dashed `INK-2` optional branch to the flat-field line and the `fl_raw` line. Bottom of the column: one ANNOTATION downstream line.
7. *Provenance footnote* (ANNOTATION, `INK-2`, bottom-left at y ≈ 6.05, left margin) — module basenames only.
8. *Locator inset* (bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y = 6.55). 18-segment rail; fill the **REGISTER**-phase segment(s) that F19 assigns to "load fluorescence + per-cell readout"; caption `S## · REGISTER` with the stage number taken from F19 — do not invent it. The result column must stop at y 5.85 so it does not collide.

Not a plot — there are no axes, no ranges, no ticks anywhere in this figure. The only quantities on the canvas are the measured per-plane peaks `[8, 8, 255]`, the test's `100.0`, and one placeholder value.

**Color & style application**

- `FL1` `#2E74D9` (dark `#5B9BF5`) — the fluorescence channel throughout: the input tile squares (35 % tint fill, 1 px `FL1` border, per the fluorescence-tile motif), the **counted** pixel-centre dots, the number chip's left accent bar, and the 3 px left rule of the TAKEAWAY strip. This is the dominant semantic colour of the figure.
- `CELL-EDGE` `#E8B10A` (dark `#F5C534`) — the segmentation outline polygon in the inset and the cell glyph outlines in the shared-frame node, 2 px closed stroke only, never a fill.
- `BF` fill `#E9EBEE` / stroke `#8C9196` — the brightfield square and the cell glyph interiors. The cell glyph motif is reused verbatim (Huh7, aspect ≈ 1.1).
- `NEUTRAL-3` `#98A1AC` — the **uncounted** pixel-centre dots, drawn as open rings (fill state, not hue, carries the distinction; the grayscale test passes because filled-vs-open is shape).
- `GATE` — `INK` outline diamond on `PANEL` fill. `PROBLEM` `#C0392B` for the reject arm (2 px dashed, `✕` at midpoint), the problem badge, and the rejection text. `INK` `#1F2937` for the PASS causality arrow.
- `FIX` `#0F766E` — the "✓ GUARD" badge on the inset only. No nucleus glyph appears in this figure, so the FIX/NUCLEUS adjacency rule is not engaged.
- `PANEL` `#F5F7FA`, `RULE` `#C7CDD6` — inset fill, pixel-grid hairlines, chip fills. `INK-2` `#5B6572` — dimension bracket, dataflow arrows, all annotation and every placeholder string.
- No `RAMAN-532` green anywhere: no laser, no spectrum, no prediction is on this canvas. No `FL2`, no `SIG`, no `EXCLUDED` hatch.
- Motifs reused: fluorescence-tile, cell glyph, dataflow-vs-causality arrows, gate/reject diamond, problem badge, fix badge, locator rail.

**Annotations & callouts**

- Title: `One number: how a per-cell fluorescence readout is computed`
- Node 1 heading: `Fluorescence tiff` · sub-line (mono): `tifffile.imread → as_channel_stack → (N, H, W)`
- Arrow payload: `max over planes (per pixel)`
- Node 1 annotation: `RGB export of one stain: per-plane peaks ≈ [8, 8, 255]. Mean and perceptual luminance rejected.`
- Gate text: `FL (H, W) = BF (H, W) ?` · pass arm: `PASS` · reject arm: `REJECT →`
- Reject chip: problem badge + `FL rejected: "…they must be the same field of view."` + `No transform is fitted — no scale, no shift, no shear.`
- Rotate chip: `Only orientation control: "Rotate Fluorescence Image 90°" (np.rot90, k · 90°)`
- Node 3 labels: `Brightfield` / `Fluorescence` · bracket: `identical pixel grid (H × W px)`
- Inset heading: `Which pixels count`
- Inset callout A: `centre inside → counted`
- Inset callout B: `centre outside → not counted`
- Inset sub-line: `outline = contour of the Cellpose label, simplified to 1 px`
- Guard badge: `✓ GUARD` + `test_cell_mean_intensity_picks_inside_pixels: a 4 × 4 block of 100 inside [5.5, 9.5]² returns exactly 100.0`
- Result column heading: `Arithmetic mean of the counted pixels`
- Number chip: `fl[cid]` · `Mean intensity (camera counts)` · `[PLACEHOLDER — presenter to supply]`
- Optional branch: `optional ÷ illumination field at the cell centroid (off by default)` and `fl_raw[cid] — the raw value is always kept`
- NaN line: `empty bbox → NaN → the cell drops out of gating`
- Downstream line: `→ FL gating axis · WITec target list · ML target`
- Footnote (mono): `fl_channels.py · segment_mosaic.py · targeting_segmentation.py`
- Locator caption: `S## · REGISTER`
- Takeaway strip: `A cell's fluorescence is the plain mean over pixels whose centres fall inside its outline — on the brightfield's own pixel grid, not a fitted alignment.`

**Deliberately omitted**

- The legacy landmark-registration CLI path (`register_landmarks.py`, similarity fit, RMS in FL pixels) — it is a different data path and gets its own figure; mixing them here would destroy the "no fit" claim.
- Gate thresholds, group assignment and top-N capping (`assign_groups`, `resolve_gates`, `cap_gate_targets`) — downstream of this scalar, separate figure.
- Flat-field estimator internals (polynomial vs local, `stride=4`, `sigma=80`, `grid=24`, `dark_pct=2.0`) — the takeaway does not depend on them.
- Multi-channel bookkeeping (`cid` strings, `unique_channel_names`, `migrate_fl_identity`) — an identity-plumbing story, not a definition story.
- The engineering note that the compute runs on the Qt main thread because a threaded version segfaulted — real, but an Engineering-section fact.

**Data / assets needed**

Fully schematic — nothing must be exported from the repo to draw this. Two optional upgrades if the presenter wants them: (a) one real fluorescence value to replace `[PLACEHOLDER — presenter to supply]` in the number chip, read from any saved session's `mosaic_cells.csv` / a cell's `fl` entry; (b) a ≤ 0.6 in true crop of a segmented cell with its amber outline over the fluorescence plane, screenshotted from Targeting Setup, placed *beside* — never inside — the schematic pixel grid, which must stay diagrammatic so the centre dots remain legible. If (b) is used it needs a 1 px `RULE` border on the dark variant. The stage number for the locator caption comes from F19, not from the repo.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in vector diagram, white `#FFFFFF` background, Inter type, no shadows or 3D. Top-left title "One number: how a per-cell fluorescence readout is computed"; "METHODS" small at top-right. Upper row, left to right: three overlapping small blue-tinted squares (`#2E74D9` border, 35 % tint fill) merging via a grey arrow labelled "max over planes" into one square; then a diamond outlined `#1F2937` reading "FL (H, W) = BF (H, W) ?" with a solid arrow right labelled "PASS" and a dashed crimson `#C0392B` arrow down labelled "REJECT →"; then two identical stacked squares labelled "Brightfield" and "Fluorescence", each containing the same amber-outlined (`#E8B10A`) rounded cell shape at the same position, with a bracket labelled "identical pixel grid (H × W px)". Lower centre, the largest element: a light `#F5F7FA` panel holding a 12 × 6 grid of square pixels with hairline `#C7CDD6` borders, a small dot at every pixel centre, and one irregular closed amber outline drawn across it; dots inside the outline are solid blue `#2E74D9` discs, dots outside are open grey `#98A1AC` rings. Two leader callouts read "centre inside → counted" and "centre outside → not counted". Lower right: a chip with a blue left bar reading "fl[cid] — mean intensity (camera counts)". Bottom-left crimson badge: "FL rejected: they must be the same field of view."

---

### F33 — Two different 'backgrounds', two different arithmetics

**Section:** Methods · **Priority:** core · **Type:** side-by-side comparison graphic with the two equations, the background-pixel selection mask, and a per-round timeline inset

**Why this figure exists**

The platform applies two corrections that an audience will hear as the same word. One divides a per-cell fluorescence scalar by a smooth illumination field estimated from the same image's cell-free pixels; the other subtracts a measured blank spectrum, per wavenumber, from a raw Raman spectrum before any preprocessing runs. They act on different data, use opposite arithmetic, and happen at different stages of the pipeline — so a methods paragraph that says "background-corrected" without saying which one is genuinely ambiguous. The fluorescence side is the most quantitatively load-bearing transform in the FL path: the correction is ±30–50 % and reorders the cross-cell ranking, including about two-thirds of the top-*k* "dead" set (`RESEARCH_NOTEBOOK.md`, 2026-07-15 entry), and FL is the ML target. The Raman side carries a rule that exists purely to protect the study's own axis: blanks are averaged inside one visit and never pooled across visits, because a pooled mean belongs to no visit and would over-correct low-background rounds and under-correct high ones by equal and opposite amounts — manufacturing a between-round difference out of the correction itself (`src/raman/imaging/background.py:24-35`).

**The one takeaway**

*Fluorescence background is a multiplicative field **divided** out of one per-cell number; Raman background is a measured blank spectrum **subtracted** per wavenumber — and blanks belong to one visit, never pooled across visits.*

**What it must show**

Left column — **FLUORESCENCE (flat-field)**, all from `src/raman/imaging/fl_channels.py` unless noted:

- The per-cell raw value: mean of the FL plane over pixels whose **centres** fall inside the Cellpose outline polygon (`cell_mean_intensity`, `:66-83`). Unit: `Mean FL intensity (image counts)`.
- **Background-pixel selection**, the mask panel (`estimate_flatfield`, `:357-392`): keep only pixels that are finite, **below 0.98 × image max** (drop saturation), **above the 2nd percentile** (`dark_pct = 2.0`, drop dark debris) and **outside every cell** (`cell_mask = labels > 0`); **stride = 4** subsampling; **≥ 200 usable pixels required**, else the model returns `ok = False` and *no correction is applied*.
- The two field models (`:394-427`): **`polynomial`** (UI label `Smooth Polynomial`, the default) = weighted least-squares 2-D fit of **order 2** to per-tile **medians** on a **24 × 24** lattice, tiles needing ≥ 50 usable px; **`local`** (UI label `Local Patchy`) = nearest-clean-value fill + Gaussian smoothing at **σ = 80 strided px**, gated behind a destructive-action confirm because it can absorb a real large-scale staining gradient (`src/raman/targeting/targeting_segmentation.py:425-444`).
- **Divide-only, stated as a design decision** (`correct_readouts`, `:453-465`): no additive dark/offset subtraction, because a single image without a dark reference cannot separate offset from gain. Divisor normalised by the field mean and **clamped at 0.20** (`flatfield_divisor`, `:430-450`).
- **Dual-output contract** (`compute_readouts_dual`, `:479-503`): returns `(raw, active, provenance)`; stored as `cell["fl_raw"][cid]` (always preserved) and `cell["fl"][cid]` (active), with `_state["fl"]["readout_flatfield"][cid] = {"applied": bool, "method": str}` recorded **at compute time**, not derived from the display toggle (`targeting_segmentation.py:509-519`).
- Verified magnitude (`RESEARCH_NOTEBOOK.md`, 2026-07-15 "Flat-field FL correction validated"): correction **±30–50 %**, reorders the cross-cell ranking and ~⅔ of the top-*k* dead set; two independent illumination models agree at **Spearman 0.96 / Pearson 0.93**; field vs cell density **r = −0.10** (not cell contamination); background non-uniformity **CV 0.51 → 0.26**. Unit tests pin raw CV > 0.15 → corrected < 0.03 (polynomial) / < 0.04 (local) (`src/raman/imaging/test_fl_channels.py:238-258`).
- One caveat line: the correction also absorbs a **sample-tilt / focal-Z term** (landmark focal-Z fits a plane at R² = 1.00, ~6.67 µm per 1000 px; FL brightness tracks focal height at Pearson 0.92) — so it is a legitimate cross-cell normalisation but **not purely optical** (same notebook entry).

Right column — **RAMAN (measured blank)**, all from `src/raman/imaging/background.py` unless noted:

- `mean_blank_spectrum` averages every `("blank", cell_id)` sub-point spectrum in the `MergedResult` map and returns an `(n_wn,)` vector, or `None` when no blank qualifies (`:14-49`).
- `subtract_background` returns `spectra − background` broadcast over rows; a wavenumber-length mismatch **raises `ValueError`** so a wrong-length background can never silently mis-subtract; `None` is an exact passthrough (`:72-86`).
- **Per-visit rule** (`:24-35`): naming a round restricts the mean to blanks measured *in* that round; a named round with **no blanks of its own returns `None`, never another round's**. `backgrounds_by_round` freezes each round's background at fold time keyed by `session_id` (`:52-69`; written at `src/raman/session/session_io.py:292-310`); `{}` for a legacy well with no provenance.
- **Order of operations**: the blank is subtracted from each raw per-cell mean **and** each retained per-point spectrum **before** the preprocessor runs (`src/raman/analysis/analysis_ingest.py:129, :185`) — a measured-background removal complementary to, not a replacement for, the arPLS baseline fit (`docs/superpowers/specs/2026-07-05-background-subtraction-counters-design.md:110-114`).
- **Axis**: subtraction acts on all **1024 native detector samples** spanning ≈ **−330 to +3806 cm⁻¹**; the crop to **[370, 3100] cm⁻¹**, retaining **668** points, happens later inside the preprocessor (`RESEARCH_NOTEBOOK.md`, entry **2026-07-18 — Ask tab: equivalence (TOST) test + honest wavenumber-coverage disclosure**; `configs/config.yaml:59-60`). Unit: `Intensity (CCD counts)`.
- Blanks are physically placed on cell-free background; a click on a cell is refused with the literal message **"That spot is on a cell — pick an empty background area."** (`src/raman/targeting/targeting_gating.py:543-545`). Config: `blank_count: 10`, `blank_min_distance_um: 30.0` (`configs/config.yaml:179, 184`).
- **Both corrections are opt-in.** `subtract_background: bool = False` (`src/raman/core/app_state.py:61`); the `Apply Flatfield Correction` checkbox is constructed unchecked and restores to `False` when absent (`targeting_window.py:1960`; `targeting_session.py:466`). Scope when on: whole analysis, and the co-primary RAW arm is subtracted too (spec `:114-118`).
- **FLAG — verified honest gap.** The analysis build choke-point calls `mean_blank_spectrum(point_spectra)` with **no round argument** (`analysis_ingest.py:81`) — i.e. today's whole-analysis subtraction is the **pooled** mean over every blank in the merged result. The per-visit rule is implemented, frozen per round at save (`round_backgrounds`), and consumed by `storage_qc.background_vs_cell_drift` (`src/raman/analysis/storage_qc.py:463-475`), but is not yet the vector the build subtracts. On a single-visit well the two are identical. Draw this as an `OPEN` badge on the timeline inset, not as a footnote.
- Spectra shown in the plot: **[PLACEHOLDER — presenter to supply]** a real cell mean + mean blank pair, or the plot is marked `SCHEMATIC — NOT MEASURED`.

**Layout**

13.333 × 7.5 in. Title band, body **1.30–5.95 in**, locator at 6.03–6.55 in, takeaway strip from 6.65 in.

The body is one **three-column comparison table-graphic** — a narrow row-label rail plus two content columns — so every claim on the left has its opposite number at the same eye height on the right. Reading order: left column top-to-bottom, then right column.

- **Row-label rail**, x 0.55–2.45 (1.90 in). Right-aligned ANNOTATION text in `INK-2`, one label per row. No box, no fill.
- **Column A — FLUORESCENCE**, x 2.60–7.60 (5.00 in). Panel label `A` outside its top-left.
- **Column B — RAMAN**, x 7.75–12.78 (5.03 in). Panel label `B` outside its top-left.
- **Header row**, y 1.30–1.65. Column heads at HEAD weight: `Fluorescence — illumination field` in `FL1`, `Raman — measured blank` in `RAMAN-532`. A 3 px accent rule in the column's colour runs along the top edge of each column, full column width.
- **Row 1 — graphic**, y 1.75–3.15 (1.40 in tall), rail label `What is estimated`.
  - **A1**: two 1.30 × 1.30 in tiles side by side with a 0.20 in gap. Left tile = the FL crop with cell outlines stroked 2 px `CELL-EDGE`. Right tile = the **background-pixel selection mask**: kept pixels `NEUTRAL-1` flat fill; cells overlaid `EXCLUDED` grey + 45° hatch; a saturated blob and a dark speck each drawn as small `NEUTRAL-4` patches with leader lines. To the right of the pair, a 0.70 × 1.30 in **viridis** square = the fitted field, with a vertical colourbar 0.16 in wide, ticks at `0.20` (labelled `clamp floor`) and the max, label `Divisor D (unitless)`.
  - **B1**: one plot, 5.03 × 1.40 in, no top/right spines, ≤ 4 x-ticks. x = `Raman shift (cm⁻¹)`, ticks `−330`, `370`, `3100`, `3806`; y = `Intensity (CCD counts)`, ticks suppressed to min/max only. Three traces: raw cell spectrum 1.5 px solid `RAMAN-532`; mean blank 1.5 px **dashed** `#5B6572` (the `BLANK` motif); result 1.5 px solid `RAMAN-532` offset below with a small `−` sign between them. The `[370, 3100]` span shaded `NEUTRAL-1` at 30 % with the in-plot note `crop comes later — 668 of 1024 points kept`.
- **Row 2 — the equations**, y 3.30–4.00, rail label `Arithmetic`. Each equation is set on one line at HEAD size, centred in its column, in `INK`, with a one-line ANNOTATION qualifier beneath in `INK-2`. This row is the visual heart: the `÷` and the `−` are the two largest glyphs on the slide.
- **Rows 3–6 — the ledger**, y 4.10–5.38, four rows of 0.32 in. Rail labels: `Acts on` · `Estimated from` · `When` · `If it fails`. 1 px `RULE` hairline between rows only; no vertical rules, no fills.
- **Row 7 — the two bottom widgets**, y 5.45–5.95 (0.50 in).
  - **A7 — dual-output chips**: two 2.30 × 0.42 in `PANEL` rectangles with 1 px `RULE` borders, side by side, mono LABEL text `fl_raw` and `fl`, each with an ANNOTATION sub-line. A 0.30 in `INK-2` dataflow arrow between them carries the payload label `÷ D`.
  - **B7 — per-round timeline inset**: a horizontal `RULE` axis 4.60 in long with three tick stops labelled `session0`, `session1`, `session2` and, beneath, `storage day 0 / +N / +M`. Above each stop, a small `BLANK`-motif marker (dashed grey open circle) and its own short dashed blank trace, each boxed inside a 1 px `RULE` bracket labelled `averaged within` — with a single `PROBLEM`-dashed arrow spanning all three stops, `✕` at its midpoint, labelled `never pooled`. An `OPEN` badge (problem-badge geometry, `PANEL` fill, 1.5 px `PROBLEM` outline) sits at its left with the caption line given below.
- **Locator inset**, bottom-right, 2.60 × 0.52 in, right edge on the right margin. **Two** active runs, deliberately — the point of the figure is that the corrections happen at different stages: the PLAN run and the RE-JOIN run both filled `SOFTWARE` with 1 px `INK` outlines. Caption `S10–S13 · PLAN + S16–S18 · RE-JOIN`. *(Ranges taken from F19/F20's canonical rail; confirm before export.)*

**Color & style application**

`FL1` `#2E74D9` = the fluorescence column only (accent rule, head, equation qualifier). `RAMAN-532` `#17A81A` = the Raman column and every spectrum trace. `CELL-EDGE` `#E8B10A` = cell outlines in A1, 2 px stroke, nothing else. `EXCLUDED` `#98A1AC` + 45° hatch = pixels dropped from the background fit — the deck's existing "rejected data" encoding, reused exactly. `BLANK` (no fill, `#5B6572` 1.5 px dashed) = the mean blank spectrum and the timeline blank markers. **viridis** = the fitted illumination field, with its colourbar. `PROBLEM` `#C0392B` appears only as the struck-out `never pooled` arrow and the `OPEN` badge outline — never as a data mark, so it never sits as a same-shape sibling of a green trace. Structure is `PANEL` `#F5F7FA`, `RULE` `#C7CDD6`, type `INK` `#1F2937` / `INK-2` `#5B6572`. Motifs reused: cell glyph (`CELL-EDGE` stroke, `BF` fill) in A1, spectrum sparkline in B1, dataflow arrow in A7, struck-out forbidden path and the `OPEN` badge in B7. Takeaway strip left rule: 3 px, split 50/50 vertically — top half `FL1`, bottom half `RAMAN-532`, because the takeaway is genuinely about both halves.

**Annotations & callouts**

- Title: `Two different 'backgrounds', two different arithmetics`
- Column heads: `Fluorescence — illumination field` · `Raman — measured blank`
- Equation A: `FL_corr(cell) = FL_raw(cell) ÷ D(x_c, y_c)` — qualifier: `D = field(x_c,y_c) ÷ mean(field), clamped D ≥ 0.20 · unit unchanged`
- Equation B: `S_corr(ν̃) = S_raw(ν̃) − B_round(ν̃)` — qualifier: `B_round = mean of that round's blanks, all 1024 ν̃`
- Rail labels: `What is estimated` · `Arithmetic` · `Acts on` · `Estimated from` · `When` · `If it fails`
- `Acts on`: A `One scalar per cell (outline-mean, pixel centres inside)` · B `Every wavenumber of every spectrum`
- `Estimated from`: A `Cell-free pixels of the SAME image — cells, saturation (≥0.98·max) and debris (≤p2) dropped, stride 4` · B `Blank points the operator placed on bare substrate, n = 10, ≥ 30 µm from any cell`
- `When`: A `At segmentation, before any Raman point is exported` · B `At analysis ingest, before the arPLS baseline`
- `If it fails`: A `< 200 usable px → no correction, raw kept` · B `Wrong length → ValueError; no blanks → None (no subtraction)`
- A1 tile captions: `FL plane + outlines` · `Pixels that feed the fit`
- A1 leaders: `cells excluded` · `saturated ≥ 0.98 × max` · `debris ≤ 2nd percentile`
- B1 in-plot: `crop comes later — 668 of 1024 points kept`
- A7: `fl_raw — always preserved` · `fl — active value` · arrow payload `÷ D` · below: `readout_flatfield = {applied, method}, recorded at compute time`
- B7: `averaged within a visit` · `never pooled` · `a round with no blanks of its own gets None — never a neighbour's`
- B7 `OPEN` badge: `Per-round rule implemented; the build choke-point still subtracts the pooled mean (analysis_ingest.py:81)`
- Provenance footnote, ANNOTATION `INK-2`, bottom-left of the body: `fl_channels.py · background.py · analysis_ingest.py · both corrections off by default`
- Takeaway: `Fluorescence background is divided out of one number; Raman background is subtracted from every wavenumber — and blanks belong to one visit.`

**Deliberately omitted**

- The `local` / `Local Patchy` model's internals — the default is `Smooth Polynomial` and one field model carries the point.
- The FL loader chain (channel-axis detection, max-projection, 90° rotate) — that is F32's territory, not this contrast.
- The full preprocessing recipe (despike → crop → arPLS → SG → L2) — this figure stops at "before preprocessing"; the ordering figure owns the rest.
- The ±30–50 % validation statistics and the focal-Z cause — real and important, but they are the flat-field validation figure's takeaway, not this one's.
- `cell_mask = None` as a failure mode — a genuine hazard, but it belongs in the Problems section, not a Methods contrast.

**Data / assets needed**

Mostly schematic; two real assets improve it. (1) A ~0.6 in FL crop with its Cellpose outlines and the derived background mask, plus the fitted field, generated from the presenter's session via `fl_channels.estimate_flatfield` — figures already exist locally at `data/targeting/flatfield_sanity/` (`fig1_flatfield_validation_S21.png`, `fig2_illumination_vs_focalZ_S21.png`, with `FIGURES.md` captions; under `data/`, local-only, not tracked). (2) One real cell mean spectrum and the matching mean blank on the native 1024-point axis — if not supplied, B1 must carry `SCHEMATIC — NOT MEASURED` in `INK-2` with dashed strokes. Also needed from the presenter: the actual round ids and storage-day offsets for the B7 timeline (from `AcquisitionSession.session_id` / `acq_date`), or leave them as `session0 / session1 / session2` with day offsets `[PLACEHOLDER — presenter to supply]`; and confirmation of the S-ranges in the locator caption against F19.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide on white `#FFFFFF`, Inter typeface, no shadows, no 3D, no icons. Top-left title at 28 pt: `Two different 'backgrounds', two different arithmetics`; right-aligned `METHODS` and `F33` in grey `#5B6572`. Body is a three-column comparison table: a narrow right-aligned label rail on the left, then two equal content columns headed `Fluorescence — illumination field` in blue `#2E74D9` and `Raman — measured blank` in green `#17A81A`, each with a 3 px accent rule on top. Top row of the blue column: an image tile with yellow `#E8B10A` cell outlines beside a mask tile where cells are grey `#98A1AC` with 45° hatching, plus a small viridis square with a colourbar ticked `0.20` and labelled `Divisor D (unitless)`. Top row of the green column: a line plot, x-axis `Raman shift (cm⁻¹)` ticked `−330, 370, 3100, 3806`, y-axis `Intensity (CCD counts)`, one solid green trace, one dashed grey `#5B6572` trace labelled `mean blank`, and a result trace below. Middle row, one large equation per column in dark `#1F2937`: `FL_corr(cell) = FL_raw(cell) ÷ D(x_c, y_c)` and `S_corr(ν̃) = S_raw(ν̃) − B_round(ν̃)`. Below, four hairline-separated comparison rows labelled `Acts on`, `Estimated from`, `When`, `If it fails`. Bottom of the green column: a small timeline with three stops `session0 / session1 / session2`, each holding its own dashed blank marker, and a dashed crimson `#C0392B` arrow with an `✕` spanning them labelled `never pooled`. Bottom strip: a 3 px rule and the sentence `Fluorescence background is divided out of one number; Raman background is subtracted from every wavenumber — and blanks belong to one visit.`

---

### F34 — Where the laser actually lands inside a cell

**Section:** Methods · **Priority:** core · **Type:** two-panel annotated schematic — round cell with radial spokes, spindly cell with medial-axis chain — with the elongation switch and the margin/spacing annuli drawn to scale

**Why this figure exists**

Every spectrum in this dataset is a point that one function chose, so "where exactly did you shoot the laser inside the cell?" is a fair and inevitable question, and the honest answer is neither "the centroid" nor "at random". Without this slide an audience assumes one of two wrong things: that points were placed by hand (irreproducible) or drawn uniformly at random inside the mask (which would make within-cell gradients unestimable and would let a point straddle two touching cells). It also pre-empts the second question a careful listener asks on seeing real overlays — why round Huh7 cells and spindly primary fibroblasts show visibly different dot patterns — the answer being one algorithm with one branch, not two ad-hoc rules. Finally it establishes that `p0` means the same thing in every cell in the corpus, which is what makes any later "point 0 vs point 3" comparison legitimate.

**The one takeaway**

*Point placement is shape-adaptive geometry, not random sampling: p0 is always the distance-transform peak, compact cells get radial spokes and spindly cells a medial-axis chain, and every point stays an edge-margin inside the boundary and a min-spacing apart.*

**What it must show**

- **Shared first step, both modes:** `p0 = argmax` of the Euclidean distance transform of the cell mask — the interior-most pixel. `points[0]` is always this anchor, so p0 has one fixed meaning across every cell (`src/raman/imaging/cell_sampling.py:57-59`, docstring `:23`). It is a cell-body **location** proxy and explicitly **not** a nucleus detector (`RESEARCH_NOTEBOOK.md`, 2026-07-03 entry).
- **The switch:** `elongation = √(λ₁/λ₂)` of the covariance of the mask's pixel coordinates (1.0 = round, large = spindly); `elongation > elongation_threshold = 2.0` → mode `"axial"`, otherwise mode `"radial"` (`cell_sampling.py:34-49`, default at `:212`, branch at `:259-264`). A non-finite elongation (degenerate minor axis) also routes to axial.
- **Radial (compact) pattern:** centre plus `n − 1` spokes at evenly spread angles, the first spoke rotated onto the cell's principal axis; each point sits at `frac = 0.7` of the marched distance from p0 to the safe boundary (`cell_sampling.py:76-92`). A spoke that cannot march (`rmax ≤ 0`) is dropped, not fudged.
- **Axial (elongated) pattern:** `skimage.morphology.skeletonize` → medial-axis pixels ordered by their projection on the principal axis → cumulative arc length → `n` samples at `linspace(0.08·total, 0.92·total, n)`, i.e. **8 % of the arc trimmed off each thin end**; the medial-axis point nearest the distance-transform peak is swapped into index 0 (`cell_sampling.py:95-138`). Fallback when the skeleton is missing or has fewer than `max(3, n)` pixels: a straight principal-axis transect at `frac_trim = 0.85` of the reach each way (`:108-113`, `:141-142`).
- **Why the medial axis and not a chord:** on a bent cell a straight major-axis transect leaves the mask; the skeleton route stays inside. Guarded by `test_curved_axial_stays_inside` (bent "L" bar, `src/raman/imaging/test_cell_sampling.py:66-74`).
- **Two cell-relative guards, drawn to scale:** `edge_margin_px = max(2.0, 0.07 · R_eq)` and `min_spacing_px = max(4.0, 0.28 · R_eq)`, with `R_eq = √(mask area / π)` (`cell_sampling.py:156-157`, `:195-199`). Because both are fractions of the cell's equivalent radius, the pattern is scale-independent — same geometry on a full-resolution frame or an overview. The margin exists so a finite 532 nm spot stays inside one cell (single-cell purity); the spacing so two points are not re-measuring one optical spot.
- **Safe region:** points are placed inside `safe = distance_transform ≥ edge_margin_px`; if a cell is too thin for that, `safe` relaxes to the mask so at least the centre is still returned (`cell_sampling.py:254-257`).
- **Honest shortfall:** min-spacing is enforced greedily with p0 kept first, so a small cell returns **fewer** points and says so — `info = {mode, elongation, requested, placed}` (`cell_sampling.py:16-19`, `:145-153`, `:232`, `:270`). Never a silent truncation. Guarded by `test_small_cell_returns_fewer_and_flags` (`test_cell_sampling.py:77-82`).
- **Defaults and naming:** `points_per_cell: 5` (`configs/config.yaml:180`, `targeting.points_per_cell`); each cell expands to WITec targets named `c{id}_p0 … c{id}_p{k}`, centre first (`src/raman/targeting/targeting_export.py:79`, `:88`). Points are generated in the cell's outline frame — the same frame as the stored centroid — then pushed through the identical pixel→stage conversion (`src/raman/targeting/targeting_common.py:166-183`).
- **Evidence chips (verified, drawable as ANNOTATION):** unit test — filled ellipse `a = 100 px, b = 16 px` → mode `"axial"`, spread `> 100 px` along the length, `< 40 px` across the width (`test_cell_sampling.py:53-63`); real run — all **143 cells** of the real fibroblast segmentation placed 5 points, centre in the body, spread along the spindle (`RESEARCH_NOTEBOOK.md`, 2026-07-03).
- **Laser spot size, if quoted at all:** the app computes a diffraction-limited `Ø = 1.22 λ / NA` at λ = 532 nm from the operator-entered objective NA (`src/raman/targeting/targeting_registration.py:65-68`). The objective NA for the shown data is `[PLACEHOLDER — presenter to supply]`.

**Layout**

16:9, 13.333 × 7.5 in. Title band, body 1.30–6.55 in, takeaway strip from 6.65 in, per the grid. Reading order: switch band across the top → Panel A (left) → Panel B (right) → footer strip.

**Switch band (full live width, y 1.30–2.25 in, ≈ 18 % of the body).** A single left-to-right micro-flow, all boxes `PANEL` fill / 1 px `RULE`:

1. `One cell mask` chip (0.95 × 0.45 in) → 2 px `INK-2` dataflow arrow →
2. `distance transform` chip → arrow →
3. `p0 = argmax(distance transform)` chip, its border accented 1.5 px `RAMAN-532` (this is the point that will be shot first) → arrow →
4. **`GATE` diamond**, 0.75 in across: `elongation = √(λ₁/λ₂) > 2.0 ?`
5. Two arms leave the diamond downward: left arm labelled `NO (≤ 2.0) → RADIAL` descending into Panel A; right arm labelled `YES (> 2.0) → AXIAL` descending into Panel B. Both are 2 px solid `INK` causality arrows (this is a branch, not a rejection — no crimson here).

**Panel A — "Compact cell — radial spokes" (columns 1–6, x 0.55–6.42 in, y 2.45–5.90 in, ≈ 35 % of canvas).** One large cell glyph, near-circular (aspect ≈ 1.1), drawn with `R_eq ≈ 1.30 in` so the guard radii are legible at true relative scale:

- The **edge-margin annulus** as a band between the cell outline and a dashed 1.5 px `INK-2` inset contour, band width `0.07 R_eq ≈ 0.09 in`, filled `NEUTRAL-1` at 40 %. One `INK-2` dimension line crosses it.
- `p0` at the glyph's thickest point (offset from the geometric centre, so the distance-transform idea reads), drawn as an open dashed `RAMAN-532` ring.
- A dashed `INK-2` principal-axis line through p0.
- Four hairline `INK-2` spokes from p0 to the dashed safe boundary, 90° apart, the first on the principal axis. Each carries `p1…p4` as open dashed `RAMAN-532` rings at 70 % of its length; **one** spoke shows a dimension line for the 0.7 fraction.
- One dashed `RULE` circle of radius `0.28 R_eq` centred on `p1` — the min-spacing exclusion disc.
- Mode chip bottom-left of the panel, LABEL caps: `RADIAL`.

**Panel B — "Elongated cell — medial-axis chain" (columns 7–12, x 6.72–12.78 in, same vertical extent, ≈ 35 %).** One spindly cell glyph, aspect ≈ 4, gently bent (a shallow banana), with the same edge-margin annulus encoding:

- A 2 px `INK-2` **medial axis** polyline following the bend, pole to pole.
- Five open dashed `RAMAN-532` rings on it at equal arc length; `p0` is the ring nearest the distance-transform peak, directly labelled.
- The outer 8 % of the arc at each end shaded `NEUTRAL-1` with a small bracket — the trimmed thin ends.
- One arc-length bracket between two adjacent points annotated with the min-spacing rule.
- A **struck-out straight chord** from pole to pole: 2 px dashed `PROBLEM` with a `✕` where it exits the cell outline, labelled with the reason. This is the panel's argument for the skeleton.
- Mode chip bottom-left: `AXIAL`.

**Footer strip (y 5.95–6.55 in, columns 1–8; ≈ 12 %).** At its left, one small 0.42 in cell glyph holding only **two** rings, beside the shortfall line and the literal `info` dict in mono. Two further ANNOTATION lines beneath. Columns 9–12 of this strip are reserved for the locator inset.

**Locator inset** bottom-right, 2.60 × 0.52 in, 18-segment rail, active run in the **PLAN** phase. Caption `S__ · PLAN` — exact stage index `[PLACEHOLDER — presenter to supply]` once the S1–S18 rail in F19 is fixed.

**Color & style application**

- `CELL-EDGE` `#E8B10A` — 2 px closed outline on all three cell glyphs and nothing else; never a fill.
- `BF` fill `#E9EBEE` with `#8C9196` implied stroke — the cell interiors (label-free imagery).
- `RAMAN-532` `#17A81A` — the ten target points, drawn as **open rings, 1.5 px dashed, no fill** = the *planned / candidate* state of §2.2 (these points have not been exported or acquired yet). Also the 1.5 px accent on the `p0` chip in the switch band, and the 3 px left rule of the takeaway strip.
- `PROBLEM` `#C0392B` — Panel B only, one dashed struck-out chord with a `✕`: the forbidden straight-transect path (§6.7). It is a struck-through path, never a same-shape sibling of a green mark, so the green/crimson deuteranopia rule holds.
- `GATE` — `INK` `#1F2937` outline diamond on `PANEL` `#F5F7FA` fill, for the elongation switch; both arms are solid `INK` causality arrows because both are legitimate branches.
- `INK-2` `#5B6572` — medial axis, spokes, principal axis, all dimension lines, all ANNOTATION text.
- `NEUTRAL-1` `#DDE1E7` at 40 % — the edge-margin annulus and the two trimmed end segments; the only area fills besides the cell bodies.
- `RULE` `#C7CDD6` — the min-spacing dashed circle/bracket, panel borders, chip borders.
- `SOFTWARE` `#46618C` — locator-inset active segments only.
- **No `NUCLEUS` cyan anywhere in this figure.** That absence is deliberate and stated in a callout: the distance-transform peak is a body-location proxy, not a nucleus.
- Motifs reused: **cell glyph** (Huh7 aspect ≈ 1.1 in A, pHDF aspect ≈ 4 in B), **gate/reject diamond**, **dataflow vs causality arrows**. Laser-spot glyph deliberately not drawn (see omissions).

**Annotations & callouts**

- Title: `Where the laser actually lands inside a cell`
- Section tag: `METHODS` · Figure ID: `F34`
- Switch band: `One cell mask` → `distance transform` → `p0 = argmax(distance transform)` → gate `elongation = √(λ₁/λ₂) of the mask covariance > 2.0 ?`
- Gate arms: `NO (≤ 2.0) → RADIAL` · `YES (> 2.0) → AXIAL`
- Under the p0 chip: `p0 is always the interior-most pixel — a cell-body location proxy, not a nucleus detector`
- Panel A heading: `A  Compact cell — radial spokes`
- Panel A labels: `p0 · distance-transform peak` · `principal axis — the first spoke starts here` · `n − 1 = 4 spokes, evenly spread` · `each point at 0.7 × the distance to the safe boundary` · `edge margin = max(2 px, 0.07 R_eq) — keeps the finite 532 nm spot inside one cell` · `min spacing = max(4 px, 0.28 R_eq)` · `R_eq = √(mask area / π)` · chip `RADIAL`
- Panel B heading: `B  Elongated cell — medial-axis chain`
- Panel B labels: `medial axis (skeletonize) — follows the bend` · `p0 · the medial-axis point nearest the distance-transform peak` · `5 points, equal arc length` · `8 % of the arc trimmed off each thin end` · `a straight transect would leave the cell` (on the crimson ✕) · `no usable skeleton → straight principal-axis transect at 0.85 × the reach` · chip `AXIAL`
- Footer line 1 (LABEL): `Too small for N spaced points → fewer placed, and reported:` then in mono `info = {mode, elongation, requested, placed}`
- Footer line 2 (ANNOTATION, `INK-2`): `Both guards are fractions of R_eq, so the pattern is scale-independent — full-resolution frame or overview, same geometry.`
- Footer line 3 (ANNOTATION, `INK-2`): `Default 5 points/cell (configs/config.yaml, targeting.points_per_cell); exported as c{id}_p0 … c{id}_p4, p0 first. Geometry lives in cell_sampling.py — pure, no Qt, 16 unit tests.`
- Footer line 4 (ANNOTATION, `INK-2`): `Unit test: ellipse a = 100 px, b = 16 px → axial, > 100 px along the length, < 40 px across. Real run: all 143 cells of the fibroblast segmentation placed 5 points.`
- Locator caption: `S__ · PLAN` `[PLACEHOLDER — presenter to supply]`
- Takeaway strip: `p0 is always the distance-transform peak; round cells get radial spokes and spindly cells a medial-axis chain, every point an edge-margin inside the boundary and a min-spacing apart.`

**Deliberately omitted**

- The nucleus glyph and `NUCLEUS` cyan — the anchor is a body-location proxy, and drawing a nucleus would assert a detection the method does not make.
- The to-scale laser-spot disk — a filled green disk means *acquired* in this deck, and at true scale it is invisible against a tens-of-µm cell; the margin callout carries the purity argument in words instead.
- The pixel→stage similarity transform, `overview_factor` division, and blank/negative-control spots — downstream of placement, and each owns its own figure.
- Implementation hygiene: the 1-px `_march_max` stepping and the padded false border that fixed the "cell touching the array edge gets a false interior-most corner" bug — a real fix, but it does not change the placement rule.
- The dense-grid Optimal Sensor Placement sampler (`grid_sampling.py`, 36–50+ points per cell) — a different experiment that would confuse the "5 deliberate points" message.

**Data / assets needed**

- **None required — the figure is fully schematic.** Both cell glyphs, the annuli and the spokes are drawn geometry; every number on the page is a code constant already verified above.
- *Optional real-data inset (recommended if time allows):* a crop of the Targeting Setup brightfield overlay with the **"Preview points per cell"** checkbox on (`src/raman/targeting/targeting_window.py:1245`; overlay built in `src/raman/targeting/targeting_acquisition.py:1915-1965`), showing the actual placed dots on real fibroblasts. Export ≥ 300 ppi PNG, 1 px `RULE` border, placed no larger than 1.3 in in the footer strip. If used, it must be labelled as a real screenshot; the schematic panels stay authoritative for the geometry.
- *If the presenter wants a spot diameter on the slide:* supply the objective **NA**; the app's own value is `1.22 λ / NA` at 532 nm (`targeting_registration.py:65-68`, displayed as `532 nm spot Ø …  µm`). The deck's standing 1.3 µm constant corresponds to NA ≈ 0.50; if the objective differs, the label must change. Until confirmed, write `[PLACEHOLDER — presenter to supply]`.

**Prompt for a graphics AI**

Draw a flat 16:9 scientific slide (13.333 × 7.5 in), white `#FFFFFF`, Inter type, no shadows, gradients or 3D. Top-left title `Where the laser actually lands inside a cell`; top-right `F34` above `METHODS` in grey `#5B6572`. Across the top, a small left-to-right flow of plain boxes: `One cell mask` → `distance transform` → `p0 = argmax(distance transform)` → an outlined diamond `elongation = √(λ₁/λ₂) > 2.0 ?`, with two dark arrows descending, labelled `NO (≤ 2.0) → RADIAL` (left) and `YES (> 2.0) → AXIAL` (right). Below left, panel `A Compact cell — radial spokes`: a large round cell outlined 2 px amber `#E8B10A`, filled `#E9EBEE`, with a dashed grey inset contour and a shaded ring between them labelled `edge margin = max(2 px, 0.07 R_eq)`; a green `#17A81A` open dashed ring labelled `p0` at the thickest point, four thin grey spokes to the inset contour each ending in another green open dashed ring, one labelled `0.7 × distance to the safe boundary`, plus a dashed circle labelled `min spacing = max(4 px, 0.28 R_eq)`. Below right, panel `B Elongated cell — medial-axis chain`: a bent spindle-shaped cell, same amber outline and shaded margin ring, a grey curved centreline labelled `medial axis (skeletonize)` carrying five green open dashed rings at equal arc length (`p0` labelled), shaded end segments labelled `8 % trimmed off each thin end`, and a dashed crimson `#C0392B` straight chord with an `✕` where it exits the cell, labelled `a straight transect would leave the cell`. Bottom strip: `p0 is always the distance-transform peak; round cells get radial spokes and spindly cells a medial-axis chain, every point an edge-margin inside the boundary and a min-spacing apart.`

---

### F35 — Keeping every cell in focus: the surface, the bands, and the ±tolerance guarantee

**Section:** Methods · **Priority:** core · **Type:** 1-D Z-axis figure (cell rug, fixed-width bins, set-Z at bin centres, shaded ±tolerance) beside a compact model-comparison table of held-out error vs per-band-count agreement

---

**Why this figure exists**

Focus is the gate on data existence: a spectrum taken a few micrometres off the cell plane is not a noisy measurement, it is a measurement of the wrong thing, and this coverslip's focus spans tens of micrometres across one well. The audience's first question is "how can you refocus once per band and still claim every cell was in focus?" — and the answer is a single line of arithmetic (`set_z = z0 + (bi + 0.5) * width`, `src/raman/imaging/focal_bands.py:91`) that currently lives only in a module docstring. Their second question is "and how do you know the surface you binned on is right?", which has a sharper answer than usual: the model that cross-validated *best* was rejected, because only the thin-plate spline reproduced the per-band cell counts of the actual 2026-07-05 collection. Without this figure the talk asserts "in focus by construction" and "we fit a focus surface" as two unexamined claims; with it, the guarantee is visibly a property of the binning rule rather than of the cells' luck, and the model choice becomes a defensible argument about *which criterion should judge a model*.

**The one takeaway**

*Every acquired cell is within ±2.0 µm of its band's set-Z because the set-Z is the bin centre, not the band mean — and the focus surface underneath was chosen by whether it reproduced the real collection's bands, not by which model scored best on held-out error.*

---

**What it must show**

*Panel A — the guarantee (all values verified in-repo unless flagged)*

- **The binning rule, stated once:** band width = 2 × tolerance; `nbands = max(1, ceil((z1 − z0) / width))`; `b = floor((z − z0) / width)` clipped to `[0, nbands − 1]` so the top edge folds into the last band; `set_z = z0 + (bi + 0.5) * width`. Source: `src/raman/imaging/focal_bands.py:84-86, 91`.
- **The real well's geometry:** tolerance **2.0 µm**, band width **4.0 µm**, collection-day origin **z₀ = 0.5 µm**, set-Z therefore `0.5 + (i + 0.5) × 4.0`. Source: `tools/repair_legacy_focal_bands.py:44-48`.
- **The six collected bands, by index and set-Z (µm):** `#04 → 18.5`, `#09 → 38.5`, `#11 → 46.5`, `#12 → 50.5`, `#13 → 54.5`, `#15 → 62.5`. Arithmetic from the formula above; band indices from `tools/repair_legacy_focal_bands.py:60`.
- **A cell rug:** one small mark per acquired cell at its predicted focus Z, jittered vertically inside its band. **2051 cells total** across the six bands (`RESEARCH_NOTEBOOK.md`, entry *2026-07-19 — Reconstructing a legacy well's focal bands*). Per-cell Z values are a presenter export — see *Data / assets needed*.
- **The ±tolerance envelope:** each occupied bin drawn as a filled rectangle exactly 4.0 µm wide, centred on its set-Z stem. The visual point is that the envelope **is** the bin — no rug mark can fall outside it.
- **The unit-tested guarantee:** `test_every_cell_within_tolerance_of_its_band_set_z` asserts `abs(plan.predicted_z_um[i] − band.set_z_um) <= tol + 1e-9` for every cell in every band (`src/raman/imaging/test_focal_bands.py:23-31`). *Correction to the research material: the assertion carries a `+ 1e-9` float-comparison epsilon; state it as written or state it as "≤ tolerance", not as a bare `<= tol`.*
- **The rejected alternative:** one band redrawn with set-Z at the **mean of that band's cells** — the envelope shifts off the bin and the band's extreme cells fall outside ±2.0 µm. Design rationale for the bin centre, `docs/superpowers/specs/2026-07-04-focal-z-banding-design.md:205-213` ("Band set-Z = bin center, so every cell in a band is within ±tolerance of the acquired focus **by construction**, independent of the cells' Z distribution").
- **The hull gate:** cells outside the focus-surface convex hull get no band and are never exported (`include_extrapolated=False`, `src/raman/targeting/targeting_acquisition.py:489-498`; regression test `src/raman/imaging/test_focal_bands.py:59-73`). Count of such cells on this well: **[PLACEHOLDER — presenter to supply]**.
- **The app's own control, quoted once:** tolerance spinner, range 0.1–50.0 µm, step 0.5, default **1.0 µm**, tooltip *"Focus tolerance; band width = 2×this, set-Z = band centre. Changing this recomputes bands and CLEARS collection state."* (`src/raman/targeting/targeting_window.py:1673-1682`). The well shown ran at 2.0 µm, not the default.

*Panel B — the model comparison (four rows, chronological)*

| Model | Held-out LOOCV RMS (µm) | Cells moved vs the collection record | Verdict |
|---|---|---|---|
| Stage-frame thin-plate-spline RBF (pre-2026-07-16), `smoothing = 1.0`, MAD outlier rejection `outlier_k = 3.0` → **16 of 40 landmarks dropped** on this steep well | **[PLACEHOLDER — presenter to supply]** | **[PLACEHOLDER — presenter to supply]** | SUPERSEDED (stage frame goes stale after a re-mount) |
| Offset + tilt plane, BF-pixel frame, 3 parameters (2026-07-16, `e59252b`) | **1.54** | z₀ recomputes to **2.6 µm** against the collection's **0.5 µm** — a ~half-band shift that renumbers every band | ✕ REJECTED |
| Self-tuning degree-2 quadratic, 6 parameters; upgraded from the plane only with ≥ 10 landmarks **and** ≥ 5 % lower LOOCV (2026-07-19) | **0.80** — the best score | **≈ 345 of 2051 (17 %)** drift into adjacent bands | ✕ REJECTED |
| Thin-plate spline restored in the BF-pixel frame (2026-07-19, current): `RBFInterpolator`, `kernel="thin_plate_spline"`, `_TPS_SMOOTHING = 1.0`, all 40 landmarks, no outlier rejection, selected at `_TPS_MIN_POINTS = 10` else a plane fallback | **0.92** | **2 of 2051 (0.1 %)**; z₀ recomputes to **0.45 µm** vs the collection's **0.5 µm** | ✓ SELECTED |

Sources: `RESEARCH_NOTEBOOK.md` entries *2026-07-19 — Restoring a curvature-aware focus surface* and *2026-07-19 — the original thin-plate-spline restored*; `src/raman/imaging/height_map.py:10-22, 34-35, 112-123`; `src/raman/imaging/focus_surface.py:86-121`. *Correction to the research material: `_TPS_MIN_POINTS` / `_TPS_SMOOTHING` are at `height_map.py:34-35`, not 32-34.*

- **The deciding evidence, quoted as numbers:** spline `323 · 283 · 360 · 345 · 385 · 353` against the operator's 2026-07-05 record `323 · 283 · 361 · 345 · 385 · 354` (`RESEARCH_NOTEBOOK.md`, *"2 cells of 2051"*; the record itself is pinned in `tools/repair_legacy_focal_bands.py:60`).
- **The honest cost:** the ~0.12 µm higher LOOCV is the price of that fidelity, and it is well inside the 2.0 µm band tolerance. Also honest: an RBF extrapolates steeply outside the landmark hull, which makes the hull gate more important, not less (`src/raman/imaging/height_map.py:20-22`).

---

**Layout**

Canvas 13.333 × 7.5 in. Title band top (`Keeping every cell in focus: the surface, the bands, and the ±tolerance guarantee`, TITLE 28 pt, left margin 0.55 in), `METHODS` right-aligned on the same baseline in ANNOTATION caps `INK-2`, `F35` in ANNOTATION mono above it. Body 1.30–6.55 in. Takeaway strip from y = 6.65 in.

**7 + 5 split.** Panel **A** occupies x 0.55 → 7.55 in, y 1.30 → 6.55 in. Panel **B** occupies x 7.85 → 12.78 in, y 1.30 → 5.80 in. The locator inset sits below Panel B at x 10.18 → 12.78 in, y 5.93 → 6.45 in. Panel letters `A` and `B` at HEAD 600 sit outside each box, top-left, 0.10 in left / 0.02 in up. Reading order A → B.

**Panel A** (inner padding 0.18 in), top to bottom:

1. Panel heading, y ≈ 1.48 in, HEAD 20 pt: `Fixed-width Z bands, set-Z at the bin centre`.
2. **Bin lattice + cell rug**, y 2.30 → 4.05 in, plot x 0.95 → 7.30 in. **X axis = `Focal Z (µm)`, linear, 16 → 66 µm**, so 0.131 in per µm and every 4.0 µm bin is 0.525 in wide. Twelve bins are drawn, `#04` (16.5–20.5 µm) through `#15` (60.5–64.5 µm), each as a rectangle with a 1 px hairline edge. The six **occupied** bins (`#04, #09, #11, #12, #13, #15`) are filled; the six empty ones (`#05, #06, #07, #08, #10, #14`) are outline only. A **break mark** sits on the axis just left of 16 µm with the note `z₀ = 0.5 µm — bin origin, bins #00–#03 off-axis left`.
3. **Cell rug**: one 2.5 px filled disk per acquired cell, x = its predicted focus Z, y jittered uniformly in 2.45 → 3.90 in. Draw at ~55 % opacity so density reads without a solid slab.
4. **Set-Z stems**: a 2 px vertical line at each occupied bin's centre running y 2.15 → 4.20 in, capped at the top by a 0.10 in filled down-pointing triangle. Value labels above the triangles at **two staggered heights** (y 1.90 and 2.05 in) to stop `46.5 / 50.5 / 54.5` colliding: `18.5`, `38.5`, `46.5`, `50.5`, `54.5`, `62.5`.
5. **Axis**, y 4.25 in: spine only along the bottom, no top/right spine, no gridlines. Ticks labelled at **20, 30, 40, 50, 60 µm** only (five ticks); the bin edges themselves are the fine structure and carry no tick labels. Axis title `Focal Z (µm)` centred beneath at y 4.55 in.
6. **Dimension line**, y 4.62 in, spanning bin `#12` (48.5 → 52.5 µm) with arrowheads at both edges: `band width = 2 × tolerance = 4.0 µm`. A half-arrow from the `#12` stem to the bin's right edge is labelled `± 2.0 µm`. Immediately right of it, a FIX chip.
7. **Bottom row**, y 5.05 → 6.10 in, two blocks side by side:
   - **Left (x 0.95 → 3.60 in) — the rejected alternative.** Bin `#04` blown up to 2.3 in wide: the same cell rug, but the ±2.0 µm envelope re-centred on the **mean** of those cells' Z, drawn with a dashed edge and visibly offset from the bin. The band's highest cells sit outside it; a short crimson dimension arrow from the envelope edge to the outermost cell is labelled `outside ± 2.0 µm`. A PROBLEM badge above reads `set-Z = band mean`.
   - **Right (x 3.90 → 7.30 in) — the hull gate.** One cell glyph rendered in the `EXCLUDED` encoding (grey + 45° hatch + `✕`) beside three ANNOTATION lines (see *Annotations*).

**Panel B** (inner padding 0.18 in), top to bottom:

1. Panel heading, y ≈ 1.48 in, HEAD 20 pt, two lines: `Choosing the focus surface` / `held-out score vs fidelity to the collection`.
2. **Three-column table**, y 2.00 → 5.25 in, columns `Model` (2.10 in), `Held-out LOOCV RMS (µm)` (1.05 in), `Cells moved vs the 2026-07-05 record` (1.44 in). Column headers in HEAD 600, wrapping to two lines, with a 1 px `RULE` rule beneath. Four rows, ~0.78 in tall, separated by 1 px `RULE` hairlines, chronological top to bottom (stage RBF → plane → quadratic → spline).
3. **Each row**: model name in LABEL 500 on line 1; the parameter detail in ANNOTATION `INK-2` on lines 2–3 (machine strings in mono); a verdict chip on the model cell's bottom-left. In the RMS column, the number in LABEL 500 sits **on top of a horizontal bar** scaled to the value (1.54 → 0.90 in, 0.92 → 0.54 in, 0.80 → 0.47 in; the placeholder row gets a dashed empty bar of full width). The bar is the 3 m silhouette: the plane's bar is visibly the longest, and the two shortest bars get opposite verdicts.
4. **Footnote block**, y 5.32 → 5.72 in, ANNOTATION: one mono line carrying the six-band evidence, one plain line carrying the provenance chip.
5. **Locator inset** beneath, per §5: 18-segment rail, PLAN-phase segment active, caption `S12 · PLAN` — *[PLACEHOLDER — presenter to confirm the exact stage number against F19]*.

**Takeaway strip**, y 6.65 → 7.10 in, full width, 3 px left rule in `FIX` `#0F766E`, sentence in HEAD 600 `INK`.

---

**Color & style application**

- `PAPER` `#FFFFFF` canvas · `PANEL` `#F5F7FA` for both panel fills · `RULE` `#C7CDD6` for panel borders, bin-edge hairlines and table rules · `INK` `#1F2937` for the axis, titles and the takeaway · `INK-2` `#5B6572` for tick labels, units, parameter detail and every annotation.
- **Cells = `RAMAN-532` `#17A81A` filled disks.** Per §2.2 an *acquired* target — a spot where the laser landed and a spectrum exists — is a filled green disk with no stroke. Every cell mark in this figure, in both the main lane and the counterfactual lane, is that same disk. Green never encodes in-tolerance vs out-of-tolerance; **position relative to the envelope is the only encoding of that contrast** (§3, green-vs-crimson ban).
- **Set-Z = `INSTRUMENT` `#3A3F45`**, 2 px stem + filled triangle cap. Semantically exact: the set-Z is the Z the objective is driven to. It is the darkest object in the panel, so the six stems carry the silhouette.
- **±tolerance envelope = `NEUTRAL-1` `#DDE1E7` fill** with a `RULE` hairline edge — deliberately non-semantic, because the envelope is geometry, not a statistical interval. It must **not** use `EQUIV` tint, which would falsely imply a TOST result.
- **Empty bins**: no fill, `RULE` hairline edge only. Emptiness is the encoding; no new colour.
- **`FIX` `#0F766E`** appears exactly twice, both as filled chips containing a `✓` (§2.5): `✓ WITHIN ±2.0 µm BY CONSTRUCTION` in Panel A and `✓ SELECTED` on Panel B's last row. The selected row also carries a 4 px `FIX` left accent bar. Never as an area fill.
- **`PROBLEM` `#C0392B`** appears only as badges, the two `✕ REJECTED` chips, and the single `outside ± 2.0 µm` dimension arrow — never as a same-shape sibling of a green mark.
- **`SUPERSEDED`** on row 1 uses `NEUTRAL-3` `#98A1AC` as a chip: the stage-frame RBF was not a defect, it was frame-stale.
- **`EXCLUDED` encoding** (`#98A1AC` + 45° hatch + `✕`) for the single out-of-hull cell glyph in the hull-gate callout, drawn as a cell glyph (2 px `CELL-EDGE` `#E8B10A` outline, `BF` `#E9EBEE` fill) with the hatch and `✕` over it.
- **Motifs reused:** cell glyph (§6.1) for the hull-gate callout only; dimension lines with real units (§6.5 convention) for the band width and the ±tolerance half-arrow; problem badge (§6.8) and fix badge (§6.9); the locator inset (§5).
- **Type:** Inter throughout; `RBFInterpolator`, `kernel="thin_plate_spline"`, `_TPS_SMOOTHING`, `_TPS_MIN_POINTS`, `include_extrapolated=False`, `set_z = z0 + (bi + 0.5) * width` and the six-number count strings in JetBrains Mono at the surrounding step.
- **Dark variant:** `RAMAN-532` → `#3FD13F`, `INSTRUMENT` → `#8B949E`, `FIX` → `#31A79D`, `PROBLEM` → `#E8695B`, `NEUTRAL-1` envelope → `#2A313A`; layout, hatch, dashes and marker shapes identical.

---

**Annotations & callouts**

- Title: `Keeping every cell in focus: the surface, the bands, and the ±tolerance guarantee`
- Panel A heading: `Fixed-width Z bands, set-Z at the bin centre`
- Formula callout, top-right of Panel A's lane, ANNOTATION mono: `set_z = z0 + (bi + 0.5) × width     width = 2 × tolerance`
- Axis title: `Focal Z (µm)` · Break-mark note: `z₀ = 0.5 µm — bin origin, bins #00–#03 off-axis left`
- Set-Z labels: `18.5` `38.5` `46.5` `50.5` `54.5` `62.5`
- Dimension line: `band width = 2 × tolerance = 4.0 µm` · half-arrow: `± 2.0 µm`
- FIX chip: `✓ WITHIN ±2.0 µm BY CONSTRUCTION`
- App band-list row, ANNOTATION mono, leadered to bin `#04`: `#04  z +18.5 µm  323 cells collected`
- Test note under the FIX chip, ANNOTATION: `unit-tested: |predicted Z − set-Z| ≤ tolerance for every cell in every band — test_focal_bands.py`
- Counterfactual block: PROBLEM badge `set-Z = band mean` · envelope label `± 2.0 µm about the mean` · arrow label `outside ± 2.0 µm` · one line: `the bound then depends on how the cells happen to sit in Z`
- Hull-gate block, three ANNOTATION lines: `Outside the landmark hull → no band, never exported` / `include_extrapolated=False` (mono) / `cells dropped on this well: [PLACEHOLDER — presenter to supply]`
- Panel B heading: `Choosing the focus surface` / `held-out score vs fidelity to the collection`
- Column headers: `Model` · `Held-out LOOCV RMS (µm)` · `Cells moved vs the 2026-07-05 record`
- Chips: `SUPERSEDED` · `✕ REJECTED` · `✕ REJECTED` · `✓ SELECTED`
- Tag beside the `0.80` bar: `best held-out score`
- Footnote line 1, ANNOTATION mono: `spline 323·283·360·345·385·353   vs   record 323·283·361·345·385·354`
- Footnote line 2, ANNOTATION: `well HDF7_2D_26 · n = 2051 cells · 40 landmarks · tolerance 2.0 µm · band width 4.0 µm · single well, single collection`
- Locator caption: `S12 · PLAN`
- Takeaway strip: `Every acquired cell is within ±2.0 µm of its band's set-Z because the set-Z is the bin centre, not the band mean — and the surface underneath was chosen by whether it reproduced the real collection's bands, not by which model scored best.`

---

**Deliberately omitted**

- **Blanks riding the cell-plane band** (`bin_blanks_to_bands`, `focal_bands.py:132-158`) — a second methods point that would need a second mark class on the same axis.
- **The wavy-vs-straight band overlay rendering** — the visual evidence for curvature belongs to the focus-surface figure, not the tolerance figure.
- **The plane's spatially clustered residuals (permutation p = 0.0005) and the ±2.9 µm 2026-07-04 saddle/twist** — statistical evidence for *why not a plane*, a different claim.
- **The per-landmark leave-one-out residual readout and the mistyped-landmark guard** — a Software/Problems figure, not this one.
- **The `n_raw_bins` / `band_index_field` overlay-agreement machinery** — implementation detail the takeaway does not depend on.

---

**Data / assets needed**

1. **Per-cell predicted focus Z for well `HDF7_2D_26`** under the current thin-plate-spline surface — the cell rug. Shape already used by the repair tool's `PREDZ_JSON` input: `{per_cell: [[cell_id, z_um, in_hull, measured], …]}` (`tools/repair_legacy_focal_bands.py:36`, `PREDZ` env var). The session itself is `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip` — **not in git** (the repo backs up source only). If this export cannot be produced, draw the rug schematically and stamp `SCHEMATIC — NOT MEASURED` in ANNOTATION `INK-2` inside the plot area with a dashed envelope edge, per §1.8.
2. **The band-mean counterfactual lane** is *computed* from the same export (the mean of band `#04`'s real Z values) — so with item 1 in hand it is real arithmetic and carries **no** schematic stamp. Without item 1 it is schematic and must be stamped.
3. **LOOCV RMS and recomputed z₀ for the pre-2026-07-16 stage-frame RBF** on these same 40 landmarks — never logged. `[PLACEHOLDER — presenter to supply]` in both of row 1's numeric cells.
4. **Count of gated cells falling outside the focus-surface hull on this well** — the code comment says Herb's wells are all Z-complete so the gate is a no-op there, but no count is recorded. `[PLACEHOLDER — presenter to supply]`.
5. **Confirm the locator stage number against F19** (`S12 · PLAN` assumed, matching F19's Ring-1 `S12 · Bin to bands` / `S12 · Re-fit focus surface`).
6. Everything else — band indices, set-Z values, counts, LOOCV numbers, z₀ values, parameter names, the tolerance-spinner range and tooltip — is verified in-repo and needs no new asset.

---

**Prompt for a graphics AI**

Draw a flat, 16:9 scientific slide (13.333 × 7.5 in), white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left in 28 pt `#1F2937`: "Keeping every cell in focus: the surface, the bands, and the ±tolerance guarantee"; "METHODS" right-aligned in 13 pt `#5B6572`. Left panel (7 columns, fill `#F5F7FA`, 1 px `#C7CDD6` border): a horizontal axis "Focal Z (µm)" from 16 to 66, ticks at 20/30/40/50/60. Draw twelve 4.0 µm-wide bins; fill six of them `#DDE1E7` (centres 18.5, 38.5, 46.5, 50.5, 54.5, 62.5 µm) and leave the rest as empty outlines. Scatter ~2051 small green `#17A81A` filled dots, vertically jittered, inside the filled bins only. At each filled bin's centre draw a 2 px dark `#3A3F45` vertical stem with a triangle cap, labelled with its value. Add a dimension line "band width = 2 × tolerance = 4.0 µm", a half-arrow "± 2.0 µm", and a teal `#0F766E` chip "✓ WITHIN ±2.0 µm BY CONSTRUCTION". Below, a small counterfactual: the same envelope re-centred on the cells' mean, dashed, with the topmost dots outside it, a crimson `#C0392B` arrow "outside ± 2.0 µm" and a crimson badge "set-Z = band mean". Right panel (5 columns): a 3-column, 4-row table — Model / Held-out LOOCV RMS (µm) / Cells moved vs the 2026-07-05 record — with values 1.54 (plane), 0.80 (quadratic, tagged "best held-out score"), 0.92 (thin-plate spline), each number sitting on a grey bar scaled to it; crimson "✕ REJECTED" chips on the plane and quadratic rows, a teal "✓ SELECTED" chip and 4 px teal left bar on the spline row. Bottom takeaway strip with a 3 px teal left rule.

---

### F36 — What the preprocessing actually does, quantified

**Section:** Methods · **Priority:** core · **Type:** horizontal axis ruler with the kept window shaded and a channel-step inset, beside a before/after spectrum zoom with the flagged channel, replacement neighbourhood, and z-threshold line

**Why this figure exists**

Two questions arrive in every talk and both are really the same question — *how much of the spectrum did you actually keep, and how much of it did you rewrite?* The first surfaces as "do your statistics test every wavenumber, or only about six hundred?", and it has a precise, already-investigated answer that is easy to fumble live: the detector delivers 1024 channels, a single contiguous crop keeps 668 of them, and every per-wavenumber test iterates exactly those 668 columns — there is no decimation, binning or resampling anywhere in the pipeline (`RESEARCH_NOTEBOOK.md`, entry **2026-07-18 — Ask tab: equivalence (TOST) test + honest wavenumber-coverage disclosure**). The second surfaces as "cosmic rays can manufacture a band — how invasive was your despiker?", and here the project has exact per-run counts from a real 6,724-pixel map, so the answer can be a quantified figure rather than a cartoon. The figure also settles a trap that would corrupt every reported band assignment: the analysis dataset carries **two** wavenumber axes, `wn` (cropped, 668) and `wn_raw` (native, 1024), and reading a peak position off the wrong one mislabels the chemistry (`src/raman/session/raman_dataset.py:57-59`). Without this slide, the methods section either over-claims ("we test the whole spectrum") or under-claims ("we test about six hundred points"), and both readings are wrong.

**The one takeaway**

*One contiguous crop takes 1024 non-uniformly spaced detector channels down to 668 tested wavenumbers — nothing is decimated or rebinned — and the despiker rewrote 1,489 of 4.49 million retained points on the real map.*

**What it must show**

All values below are verified from the repo unless flagged. Channel **indices** (140, 807) were computed read-only from `data/interim/huh7_singlecell_5_26_26/spectra.npz` by applying the shipped crop rule to the shipped axis; every wavenumber is copied from that array or from the run logs.

- **The native axis, as one ruler.** 1024 channels, `min_cm_1 = −326.4755`, `max_cm_1 = 3810.3714`, `monotonic_increasing: true`, `size_graph_match: true` (`data/interim/huh7_singlecell_5_26_26/ingest_log.yaml`; header `SizeGraph: 1024`, `XAxisUnit: rel. 1/cm`, `DataUnit: CCD cts`).
- **The single crop, with its three segments named.** `crop_range: [370.0, 3100.0]` cm⁻¹ (`configs/config.yaml:60`). Dropped low end = **channels 0–139 (140 channels), −326.48 → 368.43 cm⁻¹**. **KEPT = channels 140–807, 668 channels, 373.2310 → 3097.4024 cm⁻¹** (`n_features_kept: 668`, `output_axis_cm_1: [373.2309856, 3097.402373]`, `output_shape: [6724, 668]` — `data/processed/huh7_singlecell_5_26_26/preprocess_log.yaml`). Dropped high end = **channels 808–1023 (216 channels), 3100.87 → 3810.37 cm⁻¹**. 140 + 668 + 216 = 1024.
- **The crop is a contiguous boolean mask, frozen at fit time.** `mask = (wn >= lo) & (wn <= hi)`, stored as `kept_indices_` and reused for every later `transform()` (`src/raman/imaging/preprocess.py:170-178`). Verified contiguous on the real axis.
- **The axis is NOT uniformly spaced, and the step runs downhill.** `median_step_cm_1 = 3.9884`, `min_step_cm_1 = 3.1458`, `max_step_cm_1 = 5.2094` (ingest log). **Correction to the source material:** the step goes **5.21 → 3.15 cm⁻¹**, monotonically *decreasing* with channel index, not 3.15 → 5.21. Within the kept window it runs **4.80 → 3.47 cm⁻¹**. Cause: "the step is ~4 cm⁻¹/pixel because the CCD is linear in wavelength, not wavenumber" (`RESEARCH_NOTEBOOK.md:2213`) — and since Raman shift goes as 1/λ, a constant Δλ gives a shrinking Δν̃ as shift increases.
- **The no-decimation sentence, verbatim.** "The ONLY spectral-axis reduction in the whole pipeline is a single contiguous crop … there is NO decimation, binning, or resampling anywhere, and every per-wavenumber test … iterates ALL columns it is handed" (`RESEARCH_NOTEBOOK.md:2213-2218`). The operator's "~600 tested" *is* this cropped fingerprint window (`:2218`).
- **668 is a number that already appears in results.** "259 cells paired; EQUIVALENT at 365 of 668 wavenumbers (Cohen's d = 0.5)" (`RESEARCH_NOTEBOOK.md:2276-2277`). On the Band Assignments session the window renders rounded as **374–3097 cm⁻¹** (exactly 373.967–3096.804) and all **41** cited bands are in-window (re-checked against the current asset with `assignments_in_window()`, 0 outside; the notebook entry **2026-07-19 — Band Assignments viewer tab** says 40 because it predates the 2026-07-21 curation pass).
- **Two axes, one warning.** `wn` = cropped/preprocessed; `wn_raw` = native, the axis `spectra_raw` / `point_spectra_raw` live on (`src/raman/session/raman_dataset.py:57-59`; `wn_raw` written at `src/raman/analysis/analysis_ingest.py:217`). The validator refuses a build when `X`'s column count ≠ `len(wn)`, because "a truncated/extra wn column silently mislabels every significant wavenumber" (`src/raman/session/raman_dataset.py:178-184`).
- **Crop runs BEFORE despike — and that ordering is load-bearing.** `transform()` applies **crop → despike → baseline → denoise → normalize** (`src/raman/imaging/preprocess.py:205-239`). The module note: the discarded Rayleigh/notch wall "is a huge structural step present in nearly every pixel; if left in, it dominates the Whitaker-Hayes modified-z statistic and most points get flagged as 'spikes'" (`:13-17`). **Correction to the source material and to F20's chain string:** the class docstring's "literature-grounded" ordering line reads *despike → crop*, but the implementation and its own IMPLEMENTATION NOTE do the opposite. Draw what the code does.
- **The detection rule.** Modified z-score `0.6745 * (d − median(d)) / MAD(d)` computed on the **differentiated** spectrum `d = np.diff(y, prepend=y[0])`; MAD = 0 falls back to std; a constant spectrum returns zeros (`src/raman/imaging/preprocess.py:42-49, 64-65`). Flag where `|z| > threshold`, `despike_threshold: 7.0` — "7 is the published default" (`configs/config.yaml:55`).
- **The replacement rule.** Flagged point ← **mean of the UNFLAGGED neighbours in `[j−4, j+4]`** (`despike_window: 4`, `configs/config.yaml:56`); if no unflagged neighbour exists the point is left as-is (`preprocess.py:70-74`). Rationale, verbatim: "Real bands are preserved because they span several points consistently" (`:56-57`).
- **The honest small print on the flag count.** Because the flag lives in the differentiated domain, a one-channel spike flags **two** columns — the step up and the step down. Verified by reproducing the exact algorithm on a synthetic noisy baseline with one planted spike at channel 300: flagged indices `[300, 301]`. So `total_points_replaced` counts flagged *columns*, not spike *events*; do not divide 1,489 by 2 on the slide, just say what it counts.
- **The real yield, four numbers, from one real map.** On the Huh7 pilot (input `[6724, 1024]` → output `[6724, 668]`): `total_points_replaced: 1489`, `pixels_with_spikes: 674`, `max_per_pixel: 9`, `mean_per_pixel: 0.2214` (`data/processed/huh7_singlecell_5_26_26/preprocess_log.yaml`). **Derived, recomputed here:** 674/6724 = **10.0 %** of pixels carried ≥ 1 flagged column; 1489/(6724 × 668) = 1489/4,491,632 = **3.3 × 10⁻⁴** (0.033 %) of retained data points were replaced. Label both as derived.
- **Counts are logged per run, not estimated.** Retained on the fitted transform as `last_despike_counts_` and written into the run log (`src/raman/imaging/preprocess.py:128, 213`).
- **Both directions are pinned by tests.** A smooth spectrum flags **0** points (`test_despike_clean_spectrum_unchanged`); a planted **+5000-count** spike on a 500 ± 5 baseline is detected and the replaced value asserted **< 1000** (`test_despike_removes_a_clear_spike_on_noisy_baseline`) — `src/raman/imaging/test_preprocess.py:33-51`.
- **Not shown, flagged:** the per-pixel spike-count *distribution* is not in any log (only the four aggregates), so no histogram may be drawn.

**Layout**

Canvas 13.333 × 7.5 in, margins per §5. Title band top-left: "What the preprocessing actually does, quantified"; `F36` in ANNOTATION mono top-right, section tag `METHODS` right-aligned on the title baseline. Body y = 1.30–6.55 in. **7 + 5 column split**, reading order strictly A → B.

**Panel A — "The axis: 1024 → 668, once" · x 0.55–7.61 in (7.06 in), y 1.30–6.55 in.** `PANEL` fill, 1 px `RULE` border, 0.18 in inner padding.

- **A1 · THE RULER, y 1.60–3.10 in.** One horizontal bar, 6.70 in long × 0.48 in tall, centred at y 2.35, mapped **linearly in channel index 0 → 1023** (not in wavenumber — that is the whole point). Three segments, drawn edge-to-edge with no gaps: `[0–139]` (0.916 in), `[140–807]` (4.371 in), `[808–1023]` (1.413 in). Two thin `INK` leader ticks drop from the two segment boundaries to a wavenumber scale line 0.22 in below, labelled `368.43` and `3097.40`; the bar's two ends are labelled `−326.48` (left) and `3810.37` (right). Above the bar, at the same three positions, the channel indices `0`, `140`, `807`, `1023` in ANNOTATION mono. A dimension line with arrowheads spans the kept segment, 0.30 in above the bar, labelled `668 kept channels`. Two shorter dimension lines span the dropped ends: `140 dropped`, `216 dropped`.
- **A2 · CHANNEL-STEP INSET, y 3.45–5.35 in.** A small line plot, 6.70 × 1.55 in plot area, sharing A1's x-mapping exactly (so the kept span sits directly beneath the kept segment). **x = `Detector channel index (unitless)`, 0 → 1023**, ticks at `0 · 140 · 400 · 807 · 1023`. **y = `Step to next channel (cm⁻¹)`, 3.0 → 5.4**, four ticks `3.0 · 3.5 · 4.5 · 5.2`. One 1.5 px monotonically falling curve from (0, 5.209) to (1022, 3.146); anchor it through the verified points (140, 4.800), (500, 4.009), (807, 3.465). The kept span 140–807 is shaded in the same tint as A1's kept segment; the two dropped spans carry the same hatch. Two in-plot end labels on the curve: `5.21` at the left, `3.15` at the right. One in-plot note, two lines, upper-right: `CCD is linear in WAVELENGTH,` / `so Δν̃ shrinks as shift rises`.
- **A3 · TWO-AXES CHIP, y 5.60–6.35 in.** A 6.70 × 0.70 in sub-block, `PAPER` fill, 1 px `RULE` border, holding three ANNOTATION lines (see Annotations). This is the `wn` vs `wn_raw` warning.

**Panel B — "The despiker: what it flags, what it writes" · x 7.91–12.78 in (4.87 in), y 1.30–5.83 in.** `PANEL` fill, 1 px `RULE` border, 0.18 in inner padding. Two stacked plots sharing one x axis, then a ledger.

- **B1 · BEFORE / AFTER ZOOM, y 1.58–3.35 in.** Plot area 4.51 × 1.50 in. **x = `Raman shift (cm⁻¹)`, a ~40-channel zoom window centred on the flagged channel** — end ticks only, both labelled with real values from the chosen pixel. **y = `Intensity (CCD counts)`**, three ticks. Two overlaid traces: the **before** spectrum (thin, neutral, direct-labelled `Before`) whose single-channel excursion shoots off the top, and the **after** spectrum (2 px, green, direct-labelled `After despike`). One vertical hairline at the flagged channel `j`, carrying a small PROBLEM badge at its top with the words `cosmic ray`. A shaded band spanning `[j−4, j+4]` behind both traces, direct-labelled `±4 channels → mean of UNFLAGGED neighbours`. Only these two traces — no baseline, no SG, no L2.
- **B2 · MODIFIED-z TRACE, y 3.55–4.55 in.** Plot area 4.51 × 0.78 in, **x axis shared with B1 and drawn only once, beneath B2**. **y = `|modified z| (unitless)`**, ticks `0 · 7 · 20`. One 1.5 px neutral trace hugging zero with a spike at `j` and a mirrored spike at `j+1`; a horizontal 1.5 px dashed `INK-2` line at 7, labelled at the right `|z| = 7 → flag`. The two excursions above the line carry filled markers; everything below is left unmarked. A single ANNOTATION note under the y label: `computed on d = diff(spectrum)`.
- **B3 · YIELD LEDGER, y 4.80–5.65 in.** A 4.51 × 0.85 in block, `PAPER` fill, 1 px `RULE` border, four numbers set as a two-by-two grid: the number in LABEL weight 500, its caption in ANNOTATION beneath. This is the quantification the title promises — give it the second-most visual weight after the ruler.
- **Locator inset**, reserved corner, 2.60 × 0.52 in, right edge on the right margin, bottom edge y 6.45: 18-segment rail, the active segment filled `SOFTWARE` `#46618C` with a 1 px `INK` outline, caption `S17 · RE-JOIN`. *(Designer: RE-JOIN is S16–S18 per F20; confirm the exact stage index against the canonical rail in F19 before export.)*

**Takeaway strip** from y 6.65 in, height 0.45 in, 3 px `RAMAN-532` `#17A81A` left rule.

Approximate canvas share: Panel A ≈ 46 % (ruler 18 %, step inset 20 %, chip 8 %), Panel B ≈ 32 % (zoom 14 %, z-trace 8 %, ledger 10 %), title + takeaway + inset ≈ 22 %.

**Color & style application**

- **`RAMAN-532` `#17A81A`** — the retained window, in two coordinated places: A1's kept segment (fill at 14 % tint `#E8F6E8`, with 1.5 px solid `#17A81A` left and right edges so the crop boundaries read as hard cuts) and A2's kept span shading. Also the **after-despike** trace in B1, 2 px solid — a real measured Raman spectrum, the licensed use. Also the takeaway rule.
- **`EXCLUDED` `#98A1AC` + 45° hatch + `✕`** — the two dropped end segments in A1 and the matching spans in A2. This is the deck's fixed "dropped" encoding, and using it here makes the structural point instantly: only the two *ends* are hatched, the middle is one unbroken block. One small `✕` centred in each dropped segment of A1 only (not repeated in A2 — the shared x-mapping already carries it).
- **`NEUTRAL-3` `#98A1AC`, 1.5 px solid** — the **before** trace in B1 and the modified-z trace in B2. Before/after is the figure's one binary contrast, so it is carried by **neutral grey vs `RAMAN-532` green**, never green-vs-crimson (§3 forbids that pairing), and each arm is directly labelled.
- **`PROBLEM` `#C0392B`** — used **only** as a badge and a hairline, never as a same-shape sibling of the green trace: the 0.26 in problem badge reading `cosmic ray` and the 1 px vertical hairline dropping from it to channel `j` in B1/B2. The artifact is genuinely a defect, so the register is correct; confining it to badge + hairline keeps the deuteranopia rule satisfied.
- **`FIX` `#0F766E`** — the **±4 replacement neighbourhood** band in B1, filled at 15 % tint (`#E3F0EF`) with a 1 px `#0F766E` border and its direct text label. It is the repair, drawn as a labelled region; `NUCLEUS` cyan does not appear anywhere in this figure, so the §2.5 adjacency rule is satisfied.
- **`INK` `#1F2937`** — type, axis lines, dimension lines, the ruler's outer 1 px border. **`INK-2` `#5B6572`** — the `|z| = 7` dashed threshold line, all ANNOTATION, units, the wavenumber leader scale, and the two-axes chip body text.
- **`NEUTRAL-1` `#DDE1E7`** — inactive locator segments. **`PANEL` `#F5F7FA`** with 1 px **`RULE` `#C7CDD6`** — both panel fills; **`PAPER` `#FFFFFF`** for the A3 chip and B3 ledger so they read as insets, not third panels.
- **Motifs reused:** problem badge (§6.8), dataflow-free dimension lines with real units (§4 units rule), the `EXCLUDED` hatch+✕ encoding (§2.2), locator inset (§5). No cell glyph, no laser spot, no swimlane — this figure is entirely axis-space.
- Dark variant: swap to `#12161B` / `#1B2129` / `#39414B` / `#EDEFF2` / `#A6AEB8`, green `#3FD13F`, crimson `#E8695B`, teal `#31A79D`; hatch angles, dashes, and layout identical.

**Annotations & callouts**

- Title: `What the preprocessing actually does, quantified` · section tag `METHODS` · id `F36`.
- Panel A heading: `A · The axis: 1024 → 668, once`
- A1 above-bar labels: `ch 0` · `ch 140` · `ch 807` · `ch 1023`. Below-bar wavenumber labels: `−326.48` · `368.43` · `3097.40` · `3810.37`, with the axis title `Raman shift (cm⁻¹)` beneath.
- A1 dimension labels: `140 dropped` · `668 kept channels` · `216 dropped`
- A1 in-segment label, centred in the kept block: `crop_range = [370.0, 3100.0] cm⁻¹ · ONE contiguous mask`
- A1 footnote, ANNOTATION: `No decimation, binning or resampling anywhere. Every per-wavenumber test iterates all 668 columns.`
- A2 axis titles: `Detector channel index (unitless)` · `Step to next channel (cm⁻¹)`
- A2 in-plot: `5.21` · `3.15` · `CCD is linear in WAVELENGTH,` / `so Δν̃ shrinks as shift rises` · `kept window: 4.80 → 3.47 cm⁻¹`
- A3 chip, three lines: `Two axes live in the dataset — do not confuse them.` / `wn = 668 cropped columns (all statistics, all reported bands) · wn_raw = 1024 native (spectra_raw)` / `Build refuses if X's column count ≠ len(wn) — a stray column mislabels every significant wavenumber.`
- Panel B heading: `B · The despiker: what it flags, what it writes`
- B sub-line, ANNOTATION, directly under the heading: `Order in code: crop → despike → arPLS (λ = 1e6) → Savitzky–Golay (9, 3) → L2. Crop first, so the Rayleigh wall never enters the MAD.`
- B1 axis titles: `Raman shift (cm⁻¹)` (drawn once, under B2) · `Intensity (CCD counts)`
- B1 direct labels: `Before` · `After despike` · `±4 channels → mean of UNFLAGGED neighbours` · badge `cosmic ray`
- B2 y title: `|modified z| (unitless)`; threshold label `|z| = 7 → flag`; note `computed on d = diff(spectrum)`
- B3 ledger, four cells — number then caption: `1,489` / `points replaced (flagged columns)` · `674` / `pixels with ≥ 1 spike (10.0 % of 6,724) — derived` · `9` / `max per pixel` · `3.3 × 10⁻⁴` / `fraction of retained points rewritten — derived`
- B3 footer, ANNOTATION: `Real run: Huh7 area scan, 6,724 pixels × 668 kept channels. Counts are logged per run, not estimated.`
- B3 second footer: `A one-channel spike flags TWO columns (step up + step down), so this counts columns, not events.`
- Locator caption: `S17 · RE-JOIN`
- Takeaway strip: `One contiguous crop takes 1024 channels to 668 tested wavenumbers — nothing is decimated — and the despiker rewrote 3.3 × 10⁻⁴ of the retained points.`

**Deliberately omitted**

- The arPLS baseline, Savitzky–Golay and L2 steps as *drawn* stages — named in one line of text only; the crop-order and despike questions are what the audience actually asks, and F14's crop-order figure owns the normalize-after-crop argument.
- A spikes-per-pixel histogram — the run log stores only four aggregates, so the distribution cannot be drawn honestly.
- A wavenumber-linear version of the ruler — the channel-linear mapping is what makes the non-uniform step visible; two rulers would double the elements for no new claim.
- The MAD = 0 → std fallback and the "no unflagged neighbour → leave as-is" edge case — real, but speaker-notes material, not slide material.
- The 41 band assignments and any peak chemistry — this figure is about the axis and the artifact, not about what is on the axis; F-series band figures own that.

**Data / assets needed**

Panel A is fully drawable from constants already in the repo — no asset needed. Panel B's zoom **must be rendered from real data** to keep the figure honest; it is a small, local render:

1. Source: `data/interim/huh7_singlecell_5_26_26/spectra.npz` (keys `spectra` `(6724, 1024)` float32, `wavenumbers` `(1024,)` float64, `xy`) — **local-only, under `data/`; the repo tracks code, not data.**
2. Recipe: crop with `(wn >= 370) & (wn <= 3100)` → channels 140–807; run `whitaker_hayes_despike(X, threshold=7.0, window=4)` from `src/raman/imaging/preprocess.py`; pick any pixel whose returned `n_flagged` is small (1–2) and export a ±20-channel window around the flagged index, plus the corresponding `_modified_zscore(np.diff(y, prepend=y[0]))` trace for B2. Presenter supplies: **the chosen pixel id**, and the **two x-axis end wavenumbers** and **three y ticks** of that window.
3. Optional cross-check asset, already on disk locally: `reports/figures/huh7_singlecell_5_26_26/preprocess/01_pixel_stages.png` and `02_mean_before_after.png` (both listed in `preprocess_log.yaml → outputs.figures`). Useful for sanity, but they are not this figure — do not paste them in.
4. Everything else is verifiable text: `data/interim/.../ingest_log.yaml`, `data/processed/.../preprocess_log.yaml`, `configs/config.yaml:52-60`, `src/raman/imaging/preprocess.py:10-17, 42-75, 128, 162-179, 197-239`, `src/raman/imaging/test_preprocess.py:33-51`, `src/raman/session/raman_dataset.py:57-59, 178-184`, `src/raman/analysis/analysis_ingest.py:217`, and the dated `RESEARCH_NOTEBOOK.md` entries **2026-07-18 (wavenumber coverage)** and **2026-07-19 (Band Assignments viewer tab)**.
5. Presenter must also confirm the locator stage number against F19's final S1–S18 rail; until then print `[PLACEHOLDER — presenter to supply] · RE-JOIN`.

**Prompt for a graphics AI**

Draw a flat vector 13.333 × 7.5 in slide, white `#FFFFFF`, Inter type, no shadows, no 3D, no icons. Title top-left at 28 pt: "What the preprocessing actually does, quantified"; `F36` and `METHODS` top-right in grey `#5B6572`. Left panel (58 % width, `#F5F7FA` fill, 1 px `#C7CDD6` border), headed "A · The axis: 1024 → 668, once": one long horizontal bar mapped linearly in detector channel 0–1023, split into three touching segments — a grey `#98A1AC` 45°-hatched block with a small ✕ (channels 0–139, "140 dropped"), a pale green `#E8F6E8` block with 1.5 px `#17A81A` edges (channels 140–807, labelled "668 kept channels" and "crop_range = [370.0, 3100.0] cm⁻¹ · ONE contiguous mask"), and another hatched grey block (channels 808–1023, "216 dropped"). Print `−326.48`, `368.43`, `3097.40`, `3810.37` beneath under the axis title "Raman shift (cm⁻¹)". Below it a small line chart, same x-mapping, x "Detector channel index (unitless)", y "Step to next channel (cm⁻¹)", one falling curve from 5.21 to 3.15 with the kept span shaded green. Right panel (38 % width), headed "B · The despiker": a zoomed spectrum with a thin grey "Before" trace spiking off-scale and a 2 px green `#17A81A` "After despike" trace, a teal `#E3F0EF` band labelled "±4 channels → mean of UNFLAGGED neighbours", a small red `#C0392B` badge reading "cosmic ray"; beneath, a `|modified z| (unitless)` trace with a dashed line at 7 labelled "|z| = 7 → flag"; beneath that a four-number ledger: 1,489 / 674 / 9 / 3.3 × 10⁻⁴. Bottom takeaway bar with a 3 px `#17A81A` left rule.

---

> **REVISION: MERGE→F100** — Both report r = +0.93 shared-band and r = -0.25 class-specific on the same 2,044 cells. One figure, filed where the closure argument lives.

### F37 — One band, two biomolecules — the overlap problem, measured

**Section:** Methods · **Priority:** core · **Type:** band map over the session mean spectrum with class-coloured assignment ranges and the amide-I/C=C collision circled, plus two small per-cell scatter plots (all bands vs class-specific only)

**Why this figure exists**

Every virtual-staining audience asks the same question about interpretability: *what chemistry is the model actually reading?* The usual answer is a band-assignment slide with one arrow per wavenumber, which quietly asserts that one wavenumber means one molecule. It does not. The shipped 41-row cited table (`src/raman/analysis/chem_priors/band_assignments.json`) contains **9 rows that map to more than one biomolecule class**, including the textbook-solid 1450 cm⁻¹ CH₂/CH₃ deformation, which carries `n_sources = 4` independent source lineages and is listed literally as `"protein and lipid"`. This figure exists because the project settled that problem with a **measurement rather than an argument**: keeping shared rows makes the protein and lipid projections almost the same variable on 2044 real cells (r = +0.9275), and restricting each class score to bands belonging to exactly one class decouples them (r = −0.2493) (`RESEARCH_NOTEBOOK.md:1251-1257`). It also names the part that no band-window method can fix — protein amide I at 1655/1670 cm⁻¹ sitting on the lipid cis C=C stretch at 1660 cm⁻¹ — instead of pretending the fix was complete. Without this slide the speaker either overclaims chemical specificity or gets ambushed by the 1450 question and has no number to answer with.

**The one takeaway**

*Restricting each biomolecule score to bands that belong to exactly one class turned two nearly identical variables (r = +0.93) into decoupled ones (r = −0.25) on 2044 real cells — and named the one collision it cannot fix.*

**What it must show**

- **The session mean ± std Raman spectrum** over the measured window **374–3097 cm⁻¹**. Source: `src/raman/analysis/band_assignments_panel.py:194-195, 319` (the shipped Results "Band Assignments" viewer plots exactly this; axis labels in code are `Raman Shift (cm⁻¹)` and `Mean ± std intensity`, arm `Preprocessed (baseline-removed, L2-normalized)`). Window verified at `RESEARCH_NOTEBOOK.md`, entry **2026-07-19 — Band Assignments viewer tab**; crop config `crop_range: [370.0, 3100.0]` at `configs/config.yaml:59-60`.
- **All 41 assignment rows**, drawn as `[lo_cm1, hi_cm1]` rectangles. Verified counts from the shipped asset: **41 rows, schema_version 1**, all **41 in-window** for 374–3097 cm⁻¹ (`ba.assignments_in_window` returns 0 outside); **18 core / 23 extended**; primary-class composition **20 protein / 10 lipid / 8 nucleic acid / 3 carbohydrate**.
- **The class-specific band sets under decision D1**, verified by running `band_scores.specific_bands()` on the shipped asset:
  - `Protein (14)` — 510, 621, 643, 758, 830, 853, 936, 1004, 1032, 1552, 1606, 1616, **1655**, **1670** cm⁻¹
  - `Lipid (9)` — 719, 1063, 1128, 1300, **1660**, 1745, 2850, 2882, 3010 cm⁻¹
  - `Nucleic acid (8)` — 668, 728, 785, **811**, 1094, 1372, 1480, 1578 cm⁻¹
  - `Carbohydrate (1)` — 480 cm⁻¹ (extended tier, 0 core) → **not offered as an axis** (D2, `band_scores.py:18-20`, `SCORE_CLASSES = ("protein", "lipid", "nucleic acid")`)
- **The 9 shared rows, drawn as dropped**: 850, 940, 1080, 1127, 1240, 1265, 1340, **1450**, 2935 cm⁻¹. Verified by `len(row.classes) > 1`. Rule in code: `specific_bands()` keeps only `len(classes) == 1`; "shared rows contribute to no class" (`band_scores.py:39-49`).
- **The named collision, magnified.** Protein amide I α-helix **1655 cm⁻¹ [1650–1680]** and β-sheet/random coil **1670 cm⁻¹ [1660–1690]** vs lipid unsaturated cis C=C **1660 cm⁻¹ [1650–1670]** — all three `core` tier. At 1660 cm⁻¹ the 1655 band's membership **density** is **0.80 of peak** (recomputed: **0.8007**; matches the "~0.8" in `docs/superpowers/specs/2026-07-19-band-score-axes-design.md:57`). The 1670 density at 1660 is **0.41** (0.4111). ⚠ **Do not print this by calling `membership_kernel([1660.0], row_1655)`** — since 2026-07-21 the kernel returns a per-**bin mass** integrated over the measurement axis, and a single wavenumber defines no bin, so that call now **raises `ValueError`**. Derive the density directly, which is what the 0.80 has always meant:

  ```python
  # PYTHONPATH=src
  from raman.analysis.chem_priors.band_assignments import (
      load_band_assignment_asset, confidence_kappa, range_sigma)
  import numpy as np
  row = next(r for r in load_band_assignment_asset().assignments if r.center_cm1 == 1655.0)
  confidence_kappa(row.source_confidence) * np.exp(
      -0.5 * ((1660.0 - row.center_cm1) / range_sigma(row.lo_cm1, row.hi_cm1)) ** 2)
  # -> 0.8007374029168081   (kappa 1.0 'core', sigma 7.5 = (1680-1650)/4)
  ```
- **Two per-cell scatter plots, n = 2044 cells** (`RESEARCH_NOTEBOOK.md:1251`): all-bands control **r = +0.9275**, specific-only **r = −0.2493** (`:1256-1257`). ⚠ The notebook records these as `r` but does **not** name the estimator — write `Pearson r` only after confirming, otherwise print `r`.
- **The structural, session-independent numbers** (kernel cosine overlap, D1): protein↔lipid **0.1089**, protein↔nucleic acid **0.000017**, lipid↔nucleic acid **0.006584**. Read them off `ScoreMatrix.overlap` (`band_scores.score_matrix`) rather than asserting them. ⚠ **These superseded the long-quoted 0.251 / 0.000 / 0.003 on 2026-07-22** — do not print the old ones (nor the transient 0.117 / 0.1174 from earlier that day). Two changes caused it: `membership_kernel` became **bin-integrated and unit-mass per row** (2026-07-21), and the cosine then moved to the **analytic Gaussian overlap integral** (2026-07-22). The new values are **exact and grid-independent** — identical to six decimals on 334 / 668 / 2000 channels and on a non-uniform axis — so the old "mildly grid-dependent" hedge is gone and must not be repeated. Recompute with:

  ```python
  # PYTHONPATH=src
  import numpy as np
  from raman.analysis.chem_priors.band_assignments import load_band_assignment_asset
  from raman.analysis.chem_priors.band_scores import score_matrix
  sm = score_matrix(np.linspace(370.0, 3100.0, 668), load_band_assignment_asset().assignments)
  sm.classes, sm.overlap     # ('protein', 'lipid', 'nucleic acid')
  # protein<->lipid        0.10890899121638062
  # protein<->nucleic acid 1.748835450840849e-05
  # lipid<->nucleic acid   0.006583728484771308
  ```
- **The width caveat, on the graphic, not in the caption**: the drawn `[lo, hi]` width is the **cross-study reporting spread of the band centre** (σ = (hi−lo)/4, so the range is ≈ ±2σ), **not** the physical Voigt lineshape (`band_assignments.py:104-106, 144-147`; asset `provenance_caveats`).
- **The excitation caveat**: Raman *shift* is excitation-independent so these positions transfer to 532 nm; relative *intensities* do not (ν⁴ + resonance) — peak heights must not be read as 532 nm amplitudes (asset caveat L1).
- **Provenance**: 41 rows, schema v1, stored SHA-256 `7caa5063…8903` verified on every load (`band_assignments.py:283-288`). The registry is **13 cited sources, not "four reviews"**: 3 review compilations (Movasaghi 2007, Talari 2015, Czamara 2015), 9 primary measurements (De Gelder 2007, Chan 2009, Ilin 2015, Samuel 2022, Nowakowska 2025, Hobro 2007, Chen 2010, Ruokola 2014, Benevides 1997) and 1 primary computation (Brown 1975). Per-row primary `source` counted from the asset: Movasaghi 2007 (23 rows), Czamara 2015 (10), Talari 2015 (7), Chan 2009 (1). **De Gelder 2007 is a tier-2 PRIMARY MEASUREMENT — unpolarized bulk/solution Raman of purified biomolecules — not "a corroborating review"**; it is no row's primary `source`, but it corroborates through `n_sources`. State the asset's own rule rather than inventing one (`provenance_caveats`, the `n_sources` entry): the field "counts INDEPENDENT source lineages that report the band at a centre inside this row's `lo_cm1..hi_cm1`"; since the 2026-07-21 curation pass the registry holds both kinds, both may be counted, and "a primary measurement OUTRANKS a compilation that merely lists the same band" — but "only measurement-grade (tier-1/tier-2) sources increment the count". Tier-3 entries (Benevides 1997, polarized Raman of oriented dsRNA fibers; Brown 1975, a normal-coordinate calculation) are kept in the registry so the exclusion stays auditable and "never increment `n_sources`, never set `lo_cm1`/`hi_cm1`, and are never a row's primary `source`". The corroboration caveat survives unchanged and is still the one to speak aloud: "Shared authorship is not independence" — Movasaghi 2007 and Talari 2015 share senior authorship (Rehman group) and a common lineage, so `n_sources ≥ 2` resting only on those two is weaker corroboration than two fully independent groups.
- **Status honesty, one line**: the projection module is retained on `main` (`chem_priors/band_scores.py`, commit `c02d2b7`); the Explore score *axes* built on it were **shelved** after a pre-registered biological gate failed (`RESEARCH_NOTEBOOK.md:1181-1195`). The overlap result outlives the shelved feature — that is why it is on this slide.
- **Not to be drawn** (unverifiable here): any per-band intensity attribution, any concentration, any "% protein" number, and any claim that the three scores are independent.

**Layout**

Canvas 13.333 × 7.5 in. Title band y 0.45–1.20: `One band, two biomolecules — the overlap problem, measured` at TITLE (28 pt/600), left-aligned x = 0.55; `METHODS` right-aligned in ANNOTATION caps `INK-2` on the same baseline; `F37` in ANNOTATION mono `INK-2` directly above it at the right margin. Panel letters sit on a 0.16 in row at y 1.22, flush with each panel's left edge (deviation from §5's 0.10-in-left offset, taken so panels A and B can hug the left margin). Body y 1.42–6.55.

**Panel A — the band map (full 12 columns, x 0.55–12.78, y 1.42–4.45; ≈ 59 % of the body).** `PANEL` fill, 1 px `RULE` border, 0.18 in inner padding.

- **Left label column, x 0.73–2.00.** Rotated y-axis title at x ≈ 0.85 spanning y 1.60–3.00: `Mean ± std intensity (L2-normalised, unitless)`. Beneath it, five right-aligned lane names at LABEL 16 pt ending at x = 2.00, one per lane.
- **Shared x-axis, plot area x 2.05–12.60**, linear in wavenumber: `x(ν) = 2.05 + (ν − 374) × 0.003874` in. Axis rule at y = 4.05, ticks down 0.05 in, tick labels ANNOTATION at y 4.10–4.25, axis title `Raman shift (cm⁻¹)` centred LABEL at y ≈ 4.32. Ticks at **400, 800, 1200, 1600, 2000, 2400, 2800** plus end labels **374** and **3097**. Useful placements: 480 → x 2.46 · 1004 → 4.49 · 1450 → 6.22 · 1655 → 7.01 · 1660 → 7.03 · 1670 → 7.07 · 2850 → 11.64 · 3010 → 12.26.
- **Spectrum, y 1.60–3.00** (1.40 in tall). Single 1.5 px polyline (mean) with a ±1 std ribbon at 20 % of the same colour. **No y-axis, no y ticks** — deliberate: the excitation caveat says heights must not be read quantitatively, so an unlabelled tick would be a lie and a labelled one an invitation. State the omission in the footer line.
- **Lane stack, y 3.20–4.05.** Five lanes, each 0.15 in tall with 0.02 in gaps, top→bottom: `Protein (14)` · `Lipid (9)` · `Nucleic acid (8)` · `Carbohydrate (1)` · `Shared (9)`. Every assignment is one rectangle spanning its `[lo, hi]` on the shared x-axis, full lane height. Lane background is `PAPER`, no lane border.
- **Collision ring**, 2 px `INK` ellipse 0.30 × 0.40 in centred at (7.04, 3.29) — it encloses the 1655/1670 rectangles in the Protein lane and the 1660 rectangle in the Lipid lane. A 0.26 in **problem badge** sits at its top-left. A 1.5 px `INK-2` leader runs from the ring up-right to the zoom inset.
- **Zoom inset, x 7.70–10.90, y 1.70–2.70** (3.20 × 1.00 in), floating over the spectrum's silent 1800–2700 cm⁻¹ region so it occludes no peak. `PAPER` fill, 1 px `RULE` border. Its own mini x-axis 1640–1700 cm⁻¹, `x(ν) = 7.80 + (ν − 1640) × 0.05` in, ticks and ANNOTATION labels at **1650, 1660, 1670, 1680, 1690**. Three stacked rectangles, 0.13 in tall, in the same top-to-bottom order as the main lanes: protein 1655 → x 8.30–9.80; protein 1670 → x 8.80–10.30; lipid 1660 → x 8.30–9.30. A 1 px `INK` centre tick on each at 1655 / 1670 / 1660. A dotted `INK-2` vertical at 1660 cm⁻¹ (x = 8.80) crossing all three, with its annotation to the right. Caption `6× zoom` in ANNOTATION at the inset's top-left.
- **Footer, two ANNOTATION lines**, x 2.05, y 4.36 and (spilling below the panel is not allowed — fold the second line into the right-hand ledger if it does not fit).

**Panel B — all bands (control), x 0.55–4.15, y 4.75–6.55 (3.60 × 1.80 in).** `PANEL` fill, 1 px `RULE`. Panel title row at y 4.85 in LABEL: `All 41 bands (control)`. Plot area x 1.10–4.00, y 5.10–6.00. Axes: x = `Protein-associated band score (L2-normalised, unitless)`, y = `Lipid-associated band score (L2-normalised, unitless)` (names from `band_scores.score_labels()`, which returns `Protein-associated bands (relative)` / `Lipid-associated bands (relative)` — extend with the unit per the deck's units rule). 3 ticks per axis, values from the regenerated data or `[PLACEHOLDER — presenter to supply]`. Cloud = 2044 small filled disks; a 1.5 px straight trend line through them. `r = +0.9275` set large in the plot's upper-left; `n = 2044 cells` chip ANNOTATION in the upper-right; problem badge at the panel's top-left with `SHARED BANDS KEPT`.

**Panel C — class-specific only (shipped rule), x 4.45–8.05, y 4.75–6.55.** Identical geometry, axes and tick count to B — the two panels must be read as the same plot with one policy changed. Panel title `Class-specific bands only (D1)`. `r = −0.2493` in the same position and size as B's number. Fix badge (`✓`) at the panel's top-left with `SPECIFIC ONLY`. Reading order across B → C is the argument: tight diagonal cloud becomes a round blob.

**Right ledger, x 8.35–12.78, y 4.75–5.95.** No panel fill, a 1 px `RULE` top edge only. HEAD line: `Structural overlap (kernel cosine, unitless)`. Then three LABEL rows, value right-aligned at x = 12.78: `protein ↔ lipid  0.1089` · `protein ↔ nucleic acid  0.000017` · `lipid ↔ nucleic acid  0.006584`. Two ANNOTATION lines beneath: the exactness note, then the carbohydrate/D2 note.

**Locator inset**, bottom-right, 2.60 × 0.52 in, x 10.18–12.78, bottom edge y 6.55. Standard 18-segment rail, inactive `NEUTRAL-1` `#DDE1E7`, active run filled `SOFTWARE` `#46618C` with a 1 px `INK` outline. Caption `S16–S18 · RE-JOIN` (this is post-ingest interpretation; the range is slaved to F19/F20's rail — take the numbers from F19, do not re-derive).

**Takeaway strip**, full width from y 6.65 in, height 0.45 in: 3 px left rule in `FIX` `#0F766E`, then the takeaway sentence in HEAD (20 pt/600) `INK`.

**Color & style application**

The app's in-panel Okabe-Ito class palette (`band_assignments.py:43-49` — protein `#0072B2`, lipid `#D55E00`, nucleic `#009E73`) is **deliberately not transplanted onto this slide**: in this deck blue is `FL1`, green is `RAMAN-532`, and orange is not in the system at all, so those hues would read as fluorescence and laser. Biomolecule class has no meaning in §2, so per principle 7 it is carried by **lane position + direct text label**, and the value ladder is spent on the one thing that genuinely differs in weight — the confidence tier.

- `RAMAN-532` `#17A81A` — the mean spectrum polyline (1.5 px) and its ±1 std ribbon at 20 % tint. Nothing else on the slide is green. This is a Raman spectrum; it is the licensed use.
- `NEUTRAL-4` `#6B7480` — every **`core`**-tier assignment rectangle (18 rows), solid fill.
- `NEUTRAL-2` `#BFC6CF` — every **`extended`**-tier assignment rectangle (23 rows), solid fill. L* separation ≈ 31 against `NEUTRAL-4`, clearing the ≥25 grayscale rule for same-shape fills.
- `EXCLUDED` `#98A1AC` + **45° hatch** + a small `✕` — the 9 shared rows in the `Shared (9)` lane. This is exactly the reserved "dropped row" encoding and it is the semantic truth: D1 drops these from every class score. Fill state, not hue, carries it.
- `INK` `#1F2937` — the collision ring (2 px ellipse), the shared x-axis rule and ticks, the three centre ticks in the zoom inset, the scatter points in B and C (small filled disks at ~25 % opacity so 2044 points stay legible), all `MEASURED` type.
- `INK-2` `#5B6572` — tick labels, units, the leader line to the zoom inset, the dotted 1660 cm⁻¹ vertical (`1,3` dots), the trend lines in B and C (1.5 px), the two footer lines and the two ledger notes.
- `PROBLEM` `#C0392B` — **badges and label text only**: the badge on the collision ring, its label `Irreducible: amide I on C=C`, and the badge on Panel B. It never fills a data mark, so it can never read as a same-shape sibling of the green spectrum (§3 deuteranopia rule).
- `FIX` `#0F766E` — the badge on Panel C and the 3 px takeaway rule. Chip-and-`✓` geometry only.
- `PANEL` `#F5F7FA` on `PAPER` `#FFFFFF`, `RULE` `#C7CDD6` hairlines, `NEUTRAL-1` `#DDE1E7` for inactive locator segments.
- Motifs reused: **spectrum sparkline** grown to full size (§6.4), **problem badge** (§6.8), **fix badge** (§6.9), **locator inset** (§5). No cell glyph, no laser-spot glyph, no swimlane — this figure is chemistry, not geometry.
- Dark variant: identical layout, hatch and dash patterns; swap to the dark column (`PAPER` `#12161B`, `PANEL` `#1B2129`, `INK` `#EDEFF2`, `RAMAN-532` `#3FD13F`, `PROBLEM` `#E8695B`, `FIX` `#31A79D`, `EXCLUDED` `#6E7883`, and `NEUTRAL-4`/`NEUTRAL-2` → `#98A1AC` / `#454E59`).

**Annotations & callouts**

- Title: `One band, two biomolecules — the overlap problem, measured`
- Section tag / ID: `METHODS` · `F37`
- Panel A axes: `Raman shift (cm⁻¹)` · `Mean ± std intensity (L2-normalised, unitless)`
- Lane names: `Protein (14)` · `Lipid (9)` · `Nucleic acid (8)` · `Carbohydrate (1)` · `Shared (9)`
- Shared-lane note (ANNOTATION, right-aligned at the lane's right end): `belong to ≥ 2 classes → contribute to no score`
- Collision badge + label: `!` `Irreducible: amide I on C=C`
- Zoom inset caption and annotation: `6× zoom` · `at 1660 cm⁻¹ the 1655 band is still 0.80 of peak — no band window separates these`
- Zoom inset row labels (ANNOTATION, left of each bar): `1655 protein` · `1670 protein` · `1660 lipid`
- Panel A footer line 1: `41 cited rows, schema v1, SHA-256 7caa5063…8903 verified on load · 13-source registry: 3 review compilations (Movasaghi 2007 · Talari 2015 · Czamara 2015) + 9 primary measurements (De Gelder 2007 · Chan 2009 · Ilin 2015 · Samuel 2022 · Nowakowska 2025 · Hobro 2007 · Chen 2010 · Ruokola 2014 · Benevides 1997) + 1 computation (Brown 1975) · measurement outranks compilation; tier-3 corroborates only`
- Panel A footer line 2: `Drawn width = cross-study spread of the band centre (σ = (hi−lo)/4), not lineshape · positions transfer to 532 nm, intensities do not — no y scale is shown`
- Panel B: `All 41 bands (control)` · badge `!` `SHARED BANDS KEPT` · `r = +0.9275` · `n = 2044 cells`
- Panel C: `Class-specific bands only (D1)` · badge `✓` `SPECIFIC ONLY` · `r = −0.2493` · `n = 2044 cells`
- Scatter axes (both panels): `Protein-associated band score (L2-normalised, unitless)` · `Lipid-associated band score (L2-normalised, unitless)`
- Ledger: `Structural overlap (kernel cosine, unitless)` · `protein ↔ lipid  0.1089` · `protein ↔ nucleic acid  0.000017` · `lipid ↔ nucleic acid  0.006584`
- Ledger note 1: `Session-independent AND grid-independent: computed in closed form from the curated table, exact on any measurement axis.`
- Ledger note 2: `Carbohydrate keeps 1 specific band (480 cm⁻¹, extended) → not offered as an axis (D2).`
- Locator: `S16–S18 · RE-JOIN`
- Takeaway: `Restricting each score to bands belonging to exactly one class turned two nearly identical variables (r = +0.93) into decoupled ones (r = −0.25) on 2044 real cells.`

**Deliberately omitted**

- **A y-axis on the spectrum** — the asset's own caveat forbids reading heights as 532 nm amplitudes, so any tick would invite the wrong reading.
- **A colour legend for biomolecule class** — five directly labelled lanes already carry it; a key would restate it (§7).
- **The other 7 shared-band positions as individual text labels** — only 1450 cm⁻¹ is named, because it is the band the sceptic actually asks about (`ml-plan-revision:199`).
- **The Route-B / NNLS-MCR explanation** — it is the answer to this problem but it is a different claim, and one takeaway per figure; it belongs in the ML section.
- **The nuclear-vs-cytoplasm gate result and the shelved-axes verdict** — real and important, but a separate finding with its own numbers; one honest status line here is enough.

**Data / assets needed**

1. **The mean ± std spectrum** over 374–3097 cm⁻¹ from `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip` (1.6 GB, local-only — the repo tracks code, not data). Easiest honest route: the offscreen capture that already renders exactly this plot with all 41 overlays — `PYTHONPATH=src python -m raman.app.gui_capture --scenario band_assignments` (registered at `src/raman/app/gui_capture.py:1195, 1235`, writes `results_band_assignments`), then re-draw to this deck's system; or re-export the curve as a two-column CSV for a vector redraw.
2. **The two scatter clouds.** ⚠ `out/gate/band_scores_diagnostic.json` is **not present in the working tree** (`out/gate` does not exist; `out/` is untracked), and the `band_scores` capture scenario lives on the shelved `feat/band-score-axes` branch, not on `main`. Two acceptable options: **(a)** regenerate the per-cell scores on the shelved branch and plot the real clouds; or **(b)** draw synthetic clouds fitted to exactly the recorded r values and stamp `SCHEMATIC — NOT MEASURED` in both plot areas in ANNOTATION `INK-2` with dashed axis frames, per §1.8. The two **r values themselves are real and citable either way** (`RESEARCH_NOTEBOOK.md:1256-1257`).
3. **Nothing else needs regenerating** — the 41 band ranges, tiers, classes, the 0.1089 / 0.000017 / 0.006584 overlaps and the 0.80 peak-density value are all reproducible from the tracked asset with `PYTHONPATH=src` and the public `chem_priors` API, using the two snippets above. ⚠ The overlaps come from `ScoreMatrix.overlap`; the 0.80 must be derived from `confidence_kappa` × `range_sigma` and **not** from `membership_kernel` at a single point, which raises.
4. **Presenter to confirm before printing**: whether `r` is Pearson or Spearman (the notebook does not say); and the axis ranges/ticks for panels B and C if option (a) is taken.

**Prompt for a graphics AI**

Flat 13.333 × 7.5 in slide, white `#FFFFFF`, Inter, no shadows or gradients. Title top-left `One band, two biomolecules — the overlap problem, measured`; `METHODS` and `F37` right-aligned in `#5B6572`. Upper 60 %: a green `#17A81A` Raman spectrum with a pale ±std ribbon, x-axis `Raman shift (cm⁻¹)` 374→3097 (ticks 400–2800 by 400), **no y-axis**, rotated y label `Mean ± std intensity (L2-normalised, unitless)`. Under it five labelled lanes — `Protein (14)`, `Lipid (9)`, `Nucleic acid (8)`, `Carbohydrate (1)`, `Shared (9)` — of small rectangles at literature band ranges: `#6B7480` = core, `#BFC6CF` = extended, Shared lane `#98A1AC` with 45° hatch and `✕`. Ring the 1655/1660/1670 cluster in 2 px `#1F2937`, badge it crimson `#C0392B` `Irreducible: amide I on C=C`, lead to a `6× zoom` inset over the empty 1800–2700 region: three bars (1650–1680, 1660–1690, 1650–1670), dotted line at 1660, note `1655 band = 0.80 of peak at 1660 cm⁻¹`. Below, two identical scatters of `#1F2937` dots, axes `Protein-associated band score` vs `Lipid-associated band score`: left `All 41 bands (control)`, tight diagonal cloud, `r = +0.9275`; right `Class-specific bands only (D1)`, round blob, `r = −0.2493`; both `n = 2044 cells`. Beside them: `protein ↔ lipid 0.1089`, `protein ↔ nucleic acid 0.000017`, `lipid ↔ nucleic acid 0.006584`. Bottom: 3 px teal `#0F766E` rule plus the takeaway sentence.

---

### F38 — What is one row? point → cell → group

**Section:** Methods · **Priority:** core · **Type:** two-tier schematic (point table above, cell table below) with the aggregation arrow labelled 'mean of N points' and a cell inset showing where the coordinates are measured from

**Why this figure exists**

Every collaborator and every reviewer asks the same first question of this dataset — "what is one row?" — and the honest answer has two levels, so a one-level answer is always wrong. A cell row is not a measurement; it is the mean of the N Raman points placed inside that cell (default 5, `configs/config.yaml:180`), and the individual point spectra plus their within-cell coordinates are retained rather than discarded. Without this figure the audience silently assumes one spectrum per cell, and then the nuclear-versus-cytoplasm paired test (`src/raman/imaging/nucleus_points.py`) and per-point kriging (`src/raman/analysis/field_reconstruction.py`) look like new experiments instead of what they are — re-reads of provenance already on disk. The non-obvious half is the coordinate frame: a normalised nucleus→membrane radius for round Huh7 cells and a medial-axis frame for spindly pHDFs, because one morphology-blind coordinate is meaningless for both.

**The one takeaway**

*A cell row is an aggregation, not a primitive — the points it was averaged from, and where inside the cell each one sat, are still on file.*

**What it must show**

Point level — the record actually built by `build_point_provenance` (`src/raman/analysis/point_provenance.py:117-121`), one dict per acquired point:

- Point name, literal export template `c{id}_p{k}`, `p0` = the centre / body anchor (`src/raman/session/pointlist_results.py:21,33-50`; `src/raman/imaging/cell_sampling.py:22-24`; `src/raman/targeting/targeting_window.py:1077-1093`)
- `r_ella` = `d₁/(d₁+d₂)`, unitless, ∈ [0, 1]; 0 = nucleus centre, 1 = membrane; NaN if the geometry is degenerate (`src/raman/imaging/cell_geometry.py:59-81`)
- `(s_axial, t_lateral)` — arc-length along the cell skeleton ∈ [0, 1] × signed lateral offset ∈ [−1, 1], normalised by the local half-width (`cell_geometry.py:104-146`)
- `region` ∈ {`nucleus`, `cytoplasm`} and `dist_to_nucleus_edge`, signed pixels, **negative inside the nucleus** (`cell_geometry.py:84-101`)
- `fl_at_point` — per-channel **median over a 3×3 px neighbourhood** (`k=3`) (`cell_geometry.py:149-166`)
- the point's own spectrum, from `point_spectra = {cell_id: {sub_idx: spectrum}}`, preprocessed with the *same fitted preprocessor* as the cell means (`src/raman/analysis/analysis_ingest.py:172-191`)
- **Correction to the brief material:** the design spec also lists `role` and `focal_z` as point fields (`docs/superpowers/specs/2026-07-09-per-cell-data-model-design.md:25,35`); the built record does **not** emit them. Do not draw them.

Cell level — the analysis unit (`src/raman/analysis/analysis_ingest.py:211-219`; `src/raman/session/raman_dataset.py:41-79`):

- `ids`, `X` = preprocessed mean spectrum, `xs`/`ys`, `area` with `area_label` = `Cell Area (µm²)` when `um_per_px` is set, else `Cell Area (px²)` (`analysis_ingest.py:152-170`)
- `fl` per channel (name-keyed), `gate_group`, `round_id`, `batch_id`, plus first-class RAW `spectra_raw` / `point_spectra_raw` on the uncropped `wn_raw` axis
- `n_points` (**traced**, `len(subs)` — `point_provenance.py:92`) and morphometrics `{area, elongation, solidity, circularity}` (`cell_geometry.py:216-236`) are **derived at ingest, not stored columns**
- The `art` dict is a fixed **23-key** contract routed onto typed `RamanDataset` fields (`raman_dataset.py:9-19,243`, `ALL_KEYS`)

The aggregation, stated precisely:

- Per-cell spectrum = `np.mean` over that cell's sub-points, computed on **raw CCD counts at merge** (`src/raman/session/pointlist_results.py:186-190`; `MergedResult.spectra` docstring: "per-cell mean, raw CCD cts"), then background-subtracted and preprocessed (`analysis_ingest.py:125-149`)
- **Honesty line the figure must carry:** `X` ≠ mean of the *stored* point spectra, because L2 normalisation is per-spectrum, so `validate()` deliberately does **not** enforce a cross-level mean invariant (`RESEARCH_NOTEBOOK.md:7837-7841`)

Group level — a label column on the cell row, not a third table: `gate_group`, `round_id`, `batch_id` (`raman_dataset.py:48,53-54`; `analysis_ingest.py:114-124`).

Graceful degradation — provenance is **derived** from stored primitives (labels + point positions + masks + FL), so a legacy session yields traced `n_points` with the spatial fields NaN/None and `provenance_complete = False` (`point_provenance.py:11-14,86-88,112,132,136`). The `point_xy` / `point_region` / `point_fl` art slots are reserved and **empty at v1** — recomputed at the choke-point, not persisted (`raman_dataset.py:17-18,61-63`).

Morphology switch for the inset: radial pattern for compact cells, medial-axis pattern above `elongation_threshold = 2.0`, where elongation = √(λ₁/λ₂) of the mask coordinate covariance, 1 = round (`cell_sampling.py:34-50,212-213`).

Unverified / must be marked: any real cell id, any real per-cell N, any measured value of `r′₁`, `s_axial`, `t_lateral`, FL or area → `[PLACEHOLDER — presenter to supply]`.

**Layout**

Canvas 13.333 × 7.5 in. Title band 0.45–1.20 in: title 28 pt at the left margin (0.55 in); `METHODS` right-aligned 13 pt `INK-2` on the same baseline; `F38` in 13 pt mono `INK-2` above it. Body 1.30 → 6.55 in, split **8 + 4 columns** (left block ≈ 8.05 in wide, right block ≈ 3.88 in, 0.30 in gutter).

**Panel A (left, top; y 1.30 → 3.30 in; ≈ 30 % of canvas) — POINT LEVEL.** `PANEL` fill, 1 px `RULE` border, 0.18 in inner padding. Header line in HEAD: `POINT LEVEL — one row per acquired Raman point`, with a right-aligned ANNOTATION chip `5 points per cell (config default; range 1–50)`. Below it a column-header row in LABEL `INK-2`, six columns, left→right at approximate widths 1.05 / 1.25 / 1.45 / 1.55 / 1.15 / 1.30 in:
`Point` · `r′₁ = d₁/(d₁+d₂) (unitless)` · `(s_axial, t_lateral) (unitless)` · `Region · dist. to nucleus edge (px, signed)` · `FL at point (image counts)` · `Point spectrum (L2-normalised, unitless)`.
Directly under each header, one ANNOTATION sub-line giving the domain rather than a value: `∈ [0, 1] · 0 = nucleus centre, 1 = membrane` · `∈ [0,1] × [−1,1]` · `− inside the nucleus` · `3×3 px median` · `n_wn columns, 370–3100 cm⁻¹`. Then **five data rows**, 0.24 in tall, separated by 1 px `RULE` hairlines: names in mono `c{id}_p0` (with the parenthetical `centre`), `c{id}_p1` … `c{id}_p4`; each row carries a 0.09 in filled `RAMAN-532` disk in a narrow leading marker gutter and a 0.30 × 0.075 in `RAMAN-532` sparkline in the last column; the region cell reads `nucleus` (row 1) or `cytoplasm` (rows 2–5). A **legacy footer strip** occupies the panel's bottom 0.30 in: the same four spatial cells drawn as empty `BLANK` cells (no fill, 1.5 px `INK-2` dashed outline) with the mono string `provenance_complete = false` beside them.

**Aggregation arrow (y 3.30 → 4.05 in).** One vertical 2 px `INK-2` dataflow arrow with an open 30° V-head, starting under Panel A's spectrum column and landing on Panel B's mean-spectrum column. Payload riding it in ANNOTATION mono: `mean of N points`; one ANNOTATION line to its left: `computed on raw CCD counts at merge, then preprocessed`; one to its right: `X ≠ mean(stored point spectra) — L2 norm is per-spectrum`.

**Panel B (left, y 4.05 → 5.45 in; ≈ 17 %) — CELL LEVEL.** Same panel treatment. Header in HEAD: `CELL LEVEL — one row per cell (the analysis unit)`, right-aligned ANNOTATION chip `23-key art contract → RamanDataset`. Six columns: `Cell` (mono `c{id}` preceded by a 0.16 in `CELL-EDGE` cell outline glyph) · `n_points (n points) †` · `X — mean spectrum (L2-normalised, unitless)` · `FL per channel (image counts)` · `Cell area (µm²)` · `elongation (unitless, 1 = round) †`. **One** full data row plus one half-height ghost row fading to the panel edge (signalling more cells). The `X` cell holds a `RAMAN-532` sparkline; the FL cell holds two 0.24 in fluorescence tiles side by side (`FL1`, then `FL2`). Footnote line in ANNOTATION: `† derived at ingest from stored primitives, not a stored column` and `excluded = true drops the cell from ALL analysis at this same choke-point`.

**Group strip (left, y 5.55 → 5.95 in; ≈ 4 %).** One 0.34 in tall row of three `NEUTRAL-1`-filled chips with 1 px `RULE` borders — `gate_group`, `round_id`, `batch_id` — preceded by a LABEL line: `GROUP LEVEL — a label column on the cell row, not a third table`.

**Panel C (right block, y 1.30 → 5.85 in; ≈ 26 %) — where the coordinates are measured from.** Two stacked scenes on one `PANEL` fill.
*Top scene (y 1.55 → 3.55 in):* a round Huh7 cell glyph, aspect ≈ 1.1, ≈ 1.5 in wide, 2 px `CELL-EDGE` stroke, `BF` fill; a `NUCLEUS` ellipse (1.5 px stroke, 18 % tint) offset slightly from centre; one filled `RAMAN-532` disk in the cytoplasm; a straight ray from the nucleus centroid through the disk to the membrane, dimension-lined in `INK-2` as `d₁` (centroid→point) and `d₂` (point→membrane). Equation beneath in LABEL: `r′₁ = d₁ / (d₁ + d₂)`, sub-line `0 = nucleus centre · 1 = membrane`. Caption: `Round (Huh7) → radial ELLA frame`.
*Bottom scene (y 3.75 → 5.65 in):* a spindly pHDF glyph, aspect ≈ 4, two tapering poles, same stroke/fill; a 1.5 px `NEUTRAL-3` dashed polyline down the spine (the medial axis); one filled `RAMAN-532` disk offset from the axis; an along-axis dimension arrow from the left pole to the foot of the perpendicular labelled `s_axial ∈ [0, 1]`, and the perpendicular labelled `t_lateral ∈ [−1, 1]`. Caption: `Spindly (pHDF) → medial-axis frame`, sub-line `switch at elongation > 2.0`. One ANNOTATION note at the panel's bottom-right: `not to scale`.

Reading order: A → arrow → B → group strip → C. Panel letters `A`, `B`, `C` at HEAD size, `INK`, outside each panel's top-left, offset 0.10 in left / 0.02 in up.

**Locator inset** bottom-right, right edge on the right margin, bottom edge at 6.45 in, 2.60 × 0.52 in: 18-segment rail, active run in the **RE-JOIN** phase (this is the `analysis_ingest` choke-point). Caption `S## · RE-JOIN`, where `##` comes from the F19 master numbering; if that is not yet fixed, print `[PLACEHOLDER — presenter to supply] · RE-JOIN`.

**Takeaway strip** from y 6.65 in, 0.45 in tall, 3 px `RAMAN-532` left rule, sentence in HEAD weight 600 `INK`.

**Color & style application**

- `RAMAN-532` `#17A81A` — every acquired-point marker (filled disk = spectrum exists) and every spectrum sparkline, in both tables; also the takeaway strip's left rule, because the figure is about the Raman row.
- `CELL-EDGE` `#E8B10A` — closed 2 px outlines only: the two cell glyphs in Panel C and the 0.16 in glyph in Panel B's `Cell` column. Never a fill.
- `NUCLEUS` `#00A6C0` — the nucleus ellipse in the round-cell inset (1.5 px stroke, 18 % tint fill) and the literal word `nucleus` in Panel A's region column. `FIX` teal does not appear anywhere in this figure, so the two never collide.
- `FL1` `#2E74D9` and `FL2` `#C24BB8` — the two fluorescence tiles in Panel B (0.24 in square, 35 % tint fill, 1 px channel-colour border) and the FL-at-point tile in Panel A. Direct text labels beside them, never colour alone.
- `BF` `#E9EBEE` fill / `#8C9196` stroke — the cell body fill in Panel C.
- `BLANK` (no fill, 1.5 px `#5B6572` dashed outline) — the legacy-degrade cells in Panel A's footer. Emptiness *is* the encoding: those coordinates were never recoverable.
- `NEUTRAL-3` `#98A1AC` dashed — the medial axis. `NEUTRAL-1` `#DDE1E7` — the three group chips (non-semantic categories, value ladder only).
- `INK` `#1F2937` type and panel letters; `INK-2` `#5B6572` for units, sub-lines, dimension lines and the dataflow arrow; `RULE` `#C7CDD6` for all table hairlines and panel borders; `PANEL` `#F5F7FA` fills.
- Motifs reused verbatim: cell glyph (§6.1, round aspect ≈ 1.1 and spindly aspect ≈ 4), nucleus glyph (§6.2), laser-spot glyph in its *acquired* state (§6.3) with `not to scale`, spectrum sparkline (§6.4), fluorescence tile (§6.4), dataflow arrow (§6.7). No causality arrows, no badges, no gates.
- Redundant encoding: region is word + colour; point state is fill + shape; the legacy row is dash + empty + literal string; the two frames are separated by position and caption, not hue.

**Annotations & callouts**

- Title: `What is one row? point → cell → group`
- Panel A header: `POINT LEVEL — one row per acquired Raman point`
- Panel A chip: `5 points per cell (config default; range 1–50)`
- Panel A columns: `Point` · `r′₁ = d₁/(d₁+d₂) (unitless)` · `(s_axial, t_lateral) (unitless)` · `Region · dist. to nucleus edge (px, signed)` · `FL at point (image counts)` · `Point spectrum (L2-normalised, unitless)`
- Panel A sub-lines: `∈ [0, 1] · 0 = nucleus centre, 1 = membrane` · `∈ [0,1] × [−1,1]` · `− inside the nucleus` · `3×3 px median` · `n_wn columns, 370–3100 cm⁻¹`
- Panel A rows: `c{id}_p0 (centre)` · `c{id}_p1` · `c{id}_p2` · `c{id}_p3` · `c{id}_p4`; region cells `nucleus` / `cytoplasm`
- Panel A footer: `provenance_complete = false` · `legacy session: no positions → spatial fields absent, N still traced`
- Arrow: `mean of N points` · `computed on raw CCD counts at merge, then preprocessed` · `X ≠ mean(stored point spectra) — L2 norm is per-spectrum`
- Panel B header: `CELL LEVEL — one row per cell (the analysis unit)` · chip `23-key art contract → RamanDataset`
- Panel B columns: `Cell` · `n_points (n points) †` · `X — mean spectrum (L2-normalised, unitless)` · `FL per channel (image counts)` · `Cell area (µm²)` · `elongation (unitless, 1 = round) †`
- Panel B footnotes: `† derived at ingest from stored primitives, not a stored column` · `excluded = true drops the cell from ALL analysis at this same choke-point`
- Group strip: `GROUP LEVEL — a label column on the cell row, not a third table` · chips `gate_group` · `round_id` · `batch_id`
- Panel C top: `d₁` · `d₂` · `r′₁ = d₁ / (d₁ + d₂)` · `0 = nucleus centre · 1 = membrane` · `Round (Huh7) → radial ELLA frame`
- Panel C bottom: `s_axial ∈ [0, 1]` · `t_lateral ∈ [−1, 1]` · `Spindly (pHDF) → medial-axis frame` · `switch at elongation > 2.0` · `not to scale`
- Schematic flag (ANNOTATION, `INK-2`, once, under Panel A): `SCHEMATIC — NOT MEASURED · cells show field domains; real values: [PLACEHOLDER — presenter to supply]`
- Locator: `S## · RE-JOIN`
- Takeaway: `A cell row is an aggregation, not a primitive — the points it was averaged from, and where inside the cell each one sat, are still on file.`

**Deliberately omitted**

- `role` and `focal_z` — in the design spec but not in the built provenance record; drawing them would document code that does not exist.
- `d₁` and `d₂` as separate table columns — they are the *construction* of `r′₁` and are shown once, geometrically, in the inset instead.
- The remaining art keys (`wn`, `wn_raw`, `spectra_raw`, `point_spectra_raw`, `experiment_id`, `well_id`, `sample_meta`, `fl_cid`) — the key count is stated; enumerating 23 boxes buys nothing at 3 m.
- `validate()`'s full invariant list — one line about the mean invariant is the only part the takeaway depends on.
- The bbox-crop + 5 px margin speed trick (`point_provenance.py:33-42`) — an implementation cost, not a data-model fact.
- Downstream consumers (Ask tab paired test, kriging panel) — they are their own figures; here they would turn a schema into a flowchart.

**Data / assets needed**

Fully schematic — no plot, no micrograph, no session export required. Everything drawn is a field name, a declared domain, or a literal export string, all taken from `src/raman/analysis/point_provenance.py`, `src/raman/imaging/cell_geometry.py`, `src/raman/imaging/cell_sampling.py`, `src/raman/session/pointlist_results.py`, `src/raman/analysis/analysis_ingest.py`, `src/raman/session/raman_dataset.py`, and `configs/config.yaml:180`. Optional upgrade if the presenter wants real rows instead of domains: one real cell id, its real `n_points`, and one real `(r′₁, s_axial, t_lateral, region, FL)` tuple pulled from a loaded session — until supplied, those cells stay as `[PLACEHOLDER — presenter to supply]`. The locator stage number `S##` must come from F19.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in vector figure on white `#FFFFFF`, Inter type, no shadows, no 3D, no gradients. Title top-left 28 pt `#1F2937`: "What is one row? point → cell → group"; right-aligned 13 pt `#5B6572` "METHODS" with "F38" above it. Left two-thirds: two stacked tables on `#F5F7FA` panels with 1 px `#C7CDD6` rules. Upper table headed "POINT LEVEL — one row per acquired Raman point", six columns: Point; r′₁ = d₁/(d₁+d₂) (unitless); (s_axial, t_lateral) (unitless); Region · dist. to nucleus edge (px, signed); FL at point (image counts); Point spectrum. Five rows named in JetBrains Mono `c{id}_p0` … `c{id}_p4`, each with a small filled `#17A81A` disk and a 1.5 px `#17A81A` sparkline; the word "nucleus" in `#00A6C0`. Lower table "CELL LEVEL — one row per cell", one row: `c{id}`, n_points, a `#17A81A` mean-spectrum sparkline, two fluorescence tiles (`#2E74D9`, `#C24BB8` at 35 % tint), Cell area (µm²), elongation. Join them with a 2 px `#5B6572` downward arrow, open V-head, labelled "mean of N points". Right third: a round cell above a spindly cell, 2 px `#E8B10A` outlines, `#E9EBEE` fill, `#00A6C0` nucleus ellipse, one green dot each, dimension lines labelled d₁, d₂, s_axial, t_lateral. Bottom: a 0.45 in takeaway strip with a 3 px `#17A81A` left rule.

---

### F39 — One door: the ingest choke-point and its audit trail

**Section:** Methods · **Priority:** core · **Type:** funnel diagram: many inputs → one recipe → the single build waist with four numbered gates → validated dataset → every consumer; side panel showing the audit-log columns with one example row

**Why this figure exists**

The question in every reviewer's head is "you removed a cell after you measured it — how do I know it did not just disappear from the analyses where it was inconvenient?" The honest answer is not a promise, it is a topology: there is exactly one function that turns a merged acquisition into the analysis dataset, and every plot, statistic and model in the app reads its output. That function takes one argument — a `BuildRecipe` — and a static guard forbids it from reading anything else, which is also why the staleness fingerprint over that recipe is complete by construction rather than by vigilance. Without this slide the talk has to assert data integrity; with it, the assertion is a diagram anyone can check by reading 229 lines of source.

**The one takeaway**

*Every spectrum that reaches any plot, statistic or model passes one pure function with four gates — and every exclusion writes an append-only audit row that records whether the cell had already been measured.*

**What it must show**

- The single build function `build_art_from_merged(recipe)` — one parameter, no module-global data, no `_state`, no widgets — enforced statically by `test_build_recipe_purity.py` (`test_build_takes_only_the_recipe`; allowed globals are exactly `np`, `_STORE_DTYPE`, `_fl_gate_applies`). Source: `src/raman/analysis/analysis_ingest.py:41-47`, `src/raman/analysis/test_build_recipe_purity.py:15,42,49`.
- The recipe is the **complete** input set: 17 band-mode build inputs (`cell_ids, wavenumbers, spectra, point_spectra, groups, labels, preprocessor, um_per_px, background_on, excluded_ids, fl_by_id, round_of_cell, committed, fl_round, sessions, experiment_id, well_id`) plus `round_view` and 3 signature-only tokens. Source: `src/raman/analysis/build_recipe.py:68-107`.
- **GATE 1 — exclusion.** `keep = in_present & ~is_excluded`; excluded ids are dropped from **every** output array at once, and `n_excluded (n cells)` is counted separately from `n_unmatched (n cells)`. Source: `analysis_ingest.py:95-101`, docstring at `:52-53`.
- **GATE 2 — frozen labels (hard error).** For a **committed** well, any measured cell with no matching segmentation label raises `DataModelError` — re-segmentation after acquisition orphans acquired spectra and makes every `round_id`↔cell binding unreliable. Legacy wells (`committed=False`) keep the soft `n_unmatched` status line. Source: `analysis_ingest.py:103-112`.
- **GATE 3 — FL-round scoping.** An FL gate label is kept only for the round its FL image was taken in; out-of-round labels are dropped and **counted** in `n_gate_out_of_round (n cells)`. Source: `analysis_ingest.py:195-209`.
- **GATE 4 — alignment validation.** `RamanDataset.from_art(result).validate_or_raise("analysis_ingest")` — row lengths vs `n_obs`, `X` wavenumber columns vs `len(wn)`, ids unique + integer + finite, `set(fl) == set(fl_cid)`, and no point-layer key referencing an absent cell. Source: `analysis_ingest.py:221-228`; validator `src/raman/session/raman_dataset.py:161-235`.
- Output = the canonical **23-key** `art` contract (`RamanDataset.ALL_KEYS`), carrying `built_from` = `recipe.signature()` in the form `band:<sha256>`. Source: `raman_dataset.py:8-19,68-85`; signature at `build_recipe.py:109-144`; written to the art at `src/raman/app/explore_window.py:1391,1635` and compared at `:1857-1859`.
- Consumers, all reading the **same object** through `get_art()`: Explore scatter (`explore_window.py:2447`), Group Stats (`group_stats_panel.py:98-100` via the Results ctx closure at `results_window.py:182`), Ask (`ask_panel.py:146`), Heatmap (`heatmap_panel.py:50,123`), Results PCA/UMAP/KMeans (`results_window.py:92`), Field reconstruction (`field_reconstruction_panel.py`).
- The 9-column audit schema, verbatim: `timestamp, cell_id, x_px, y_px, area_px, action, excl_reason, was_measured, user`. Source: `src/raman/core/exclusion_log.py:9-10`.
- One **real** example row (from the before/after exclusion proof, `RESEARCH_NOTEBOOK.md:6833-6834`): `cell_id 34`, `x_px 3415.8`, `y_px 1160.9`, `area_px 5831`, `action excluded`, `excl_reason manual`, `was_measured false`. `timestamp` = `[PLACEHOLDER — presenter to supply]` (format: ISO-8601, timezone-aware, seconds) and `user` = `[PLACEHOLDER — presenter to supply]` (OS login name) — both are deliberately excluded from the golden fingerprint as volatile. Source: `targeting_common.py:150-162`.
- Scale contrast: **229 lines** is the whole ingest gate, feeding **13,074** non-test lines in `src/raman/analysis/` (measured 2026-07-20; an earlier note said 12,995 — use the measured figure).

**Layout**

Two panels, 8 + 4 columns. Reading order A (top→bottom) then B.

**Panel A — the funnel** (left, x 0.55–8.55 in, y 1.30–6.55 in). Six stacked bands, all centred on one vertical spine:

1. *Input rail* (y 1.30–1.85 in): five equal chips across the panel width — `Merged band results`, `Label mask`, `Exclude set`, `Preprocessor`, `Round / batch / well`. ANNOTATION under the rail: `17 band-mode inputs — all of them`.
2. *Funnel taper* (y 1.85–2.35 in): a symmetric trapezoid narrowing from full panel width to 3.6 in, five dataflow arrows entering the top edge.
3. *BuildRecipe box* (y 2.35–2.85 in, 3.6 in wide, centred): mono label `BuildRecipe` + one ANNOTATION line `frozen dataclass · signature() → built_from`.
4. *The waist* (y 2.95–5.05 in, 3.6 in wide, centred): a tall block headed `build_art_from_merged(recipe)` with `analysis_ingest.py · 229 lines` beneath. Inside, four numbered gate rows stacked, each 0.46 in tall: a `GATE` diamond on the left (0.40 in), the gate name at LABEL, the reject consequence at ANNOTATION. Each reject arm exits **left** as a short dashed `PROBLEM` arrow with `✕`; the pass path is the solid vertical spine continuing down the right side of the block.
5. *Validated dataset chip* (y 5.15–5.55 in, 3.6 in wide): `RamanDataset · 23 keys · validated`, with `built_from = band:<sha256>` in mono ANNOTATION.
6. *Consumer rail* (y 5.75–6.35 in): five chips fanned out to full panel width by five dataflow arrows — `Explore scatter`, `Group Stats`, `Ask`, `Heatmap`, `Results PCA/UMAP/KMeans`. ANNOTATION beneath: `all read one get_art() — plus field_reconstruction_panel.py`.

**Panel B — the audit row** (right, x 8.85–12.78 in, y 1.30–5.85 in). A 2-column transposed table, 9 rows: left column = the literal column name in mono LABEL, right column = the example value. Panel heading `exclusions_log.csv` with the sub-line `append-only · bundled in the session .zip`. The `was_measured` row is the only one with a filled tint band behind it and a short callout to its right. Below the table, two ANNOTATION lines: the `restored_but_gated` rule and the reason vocabulary.

**Locator inset** bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y = 6.55 in. Active segments = the ingest/re-join stage. Caption: `[PLACEHOLDER — presenter to supply] · RE-JOIN`.

**Color & style application**

- `FIX` `#0F766E` — the waist block only: 4 px left accent bar plus a fix badge reading `GUARD`. This is the figure's dominant semantic colour, so the TAKEAWAY strip's 3 px left rule is `FIX`.
- `SOFTWARE` `#46618C` — the `BuildRecipe` box (4 px left accent, architecture layer-block motif §6.11, solid BUILT stripe) and the active locator segments. Pure/Qt-free code is exactly what this register means.
- `PROBLEM` `#C0392B` — the four reject arms (2 px dashed, `✕` at midpoint) and the Gate 2 problem badge `HARD ERROR — DataModelError`. Crimson never appears as a same-shape sibling of the green marks.
- `GATE` — all four diamonds: `INK` `#1F2937` outline, `PANEL` `#F5F7FA` fill, identical geometry.
- `EXCLUDED` `#98A1AC` + 45° hatch + `✕` — one small cell glyph riding the Gate 1 reject arm, its outline `CELL-EDGE` `#E8B10A` (cell glyph motif §6.1).
- `RAMAN-532` `#17A81A` — the spectrum sparkline motif (§6.4) inside the `Merged band results` input chip and inside the validated-dataset chip. Nowhere else.
- `FL1` `#2E74D9` — the fluorescence-tile motif (0.30 in square, 35 % tint, 1 px border) inside the Gate 3 row only.
- `HUMAN` `#A8623C` — Panel B's heading accent bar and the small inbound arrow labelled `operator click`; the audit trail exists to record a human act.
- `NEUTRAL-1..4` — input and consumer chips (non-semantic categories), `PANEL` fill with 1 px `RULE` border, differentiated by position and direct label only.
- Type: `analysis_ingest.py`, `BuildRecipe`, `build_art_from_merged(recipe)`, `band:<sha256>` and every audit column name in JetBrains Mono; everything else Inter.

**Annotations & callouts**

- Title: `One door: the ingest choke-point and its audit trail`
- Panel A heading: `Every spectrum passes here`
- Input-rail caption: `17 band-mode inputs — all of them`
- Recipe box: `BuildRecipe` / `frozen dataclass · signature() → built_from`
- Recipe callout (right of box, `SOFTWARE`): `A new input must be a recipe field → it is automatically in the fingerprint. Nothing can be silently forgotten.`
- Waist header: `build_art_from_merged(recipe)` / `analysis_ingest.py · 229 lines` / badge `GUARD`
- Purity callout (left of waist, `FIX`): `Reads ONLY the recipe — no globals, no _state, no widgets (test_build_recipe_purity)`
- Gate 1: `1 · Excluded cells` — reject: `dropped from EVERY output array · counted as n_excluded (n cells)`
- Gate 2: `2 · Frozen labels` — reject: `committed well + unmatched cell → DataModelError. Refuse, never silently drop.` Badge: `HARD ERROR`
- Gate 3: `3 · FL round scope` — reject: `label from another round dropped · counted as n_gate_out_of_round (n cells)`
- Gate 4: `4 · Alignment` — reject: `rows, wn columns, unique ids, fl keys, point keys → validate_or_raise() refuses to build`
- Dataset chip: `RamanDataset · 23 keys · validated` / `built_from = band:<sha256>`
- Consumer-rail caption: `all read one get_art() — plus field_reconstruction_panel.py`
- Panel B heading: `exclusions_log.csv` / `append-only · bundled in the session .zip`
- Panel B rows (name → value): `timestamp` → `[PLACEHOLDER — presenter to supply]` · `cell_id` → `34` · `x_px` → `3415.8` · `y_px` → `1160.9` · `area_px` → `5831` · `action` → `excluded` · `excl_reason` → `manual` · `was_measured` → `false` · `user` → `[PLACEHOLDER — presenter to supply]`
- `was_measured` callout: `The post-acquisition question, answered in the row itself.`
- Panel B footnotes: `A restore that leaves the cell gated out is logged restored_but_gated — not restored.` and `Reasons: manual · region · outside_include · no_nucleus. All drop identically; the reason is audit only.`
- Locator caption: `[PLACEHOLDER — presenter to supply] · RE-JOIN`
- Takeaway strip: `Every spectrum that reaches any plot, statistic or model passes one pure function with four gates — and every exclusion writes an append-only audit row recording whether the cell had already been measured.`

**Deliberately omitted**

- The full 23-key list — the count is the point, the keys are speaker notes.
- The float32-storage / background-subtraction decisions — real and important, but a second takeaway (own figure).
- The signature payload's field-by-field JSON — one `band:<sha256>` token carries the idea.
- Every `validate()` check spelled out — four representative clauses, not nine.
- The region/gate-polygon log rows that share this file — they would double the audit panel for a side point.

**Data / assets needed**

None beyond the repo — the figure is schematic over verified source. If the presenter wants a live audit panel instead of the pinned example row, export one real row from the session-bundled `exclusions_log.csv` (working path `targeting_common._exclusions_log_path()`; restored from the session zip at `src/raman/session/session_io.py:756-759`) and fill in the two `[PLACEHOLDER — presenter to supply]` cells (`timestamp`, `user`) from it. All other cells are already the verified values from `RESEARCH_NOTEBOOK.md:6833-6834`.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in light slide, Inter type, no shadows or 3D. Title top-left: "One door: the ingest choke-point and its audit trail"; section tag "METHODS" and id "F39" top-right in #5B6572. Left panel (two-thirds width) is a vertical funnel on one centre spine: a row of five grey chips labelled "Merged band results", "Label mask", "Exclude set", "Preprocessor", "Round / batch / well"; five arrows converging through a narrowing trapezoid into a box labelled "BuildRecipe" with a 4 px #46618C left bar; then a tall block "build_art_from_merged(recipe)" with a 4 px #0F766E left bar and a teal #0F766E "GUARD" badge, containing four numbered rows each with a small diamond (#1F2937 outline, #F5F7FA fill): "1 · Excluded cells", "2 · Frozen labels", "3 · FL round scope", "4 · Alignment". Each row sends a short dashed #C0392B arrow with an ✕ out to the left; the solid #1F2937 spine continues down to a chip "RamanDataset · 23 keys · validated", then fans out to five chips: "Explore scatter", "Group Stats", "Ask", "Heatmap", "Results PCA/UMAP/KMeans". Right panel: a nine-row two-column table headed "exclusions_log.csv" (monospace column names timestamp, cell_id, x_px, y_px, area_px, action, excl_reason, was_measured, user; values 34, 3415.8, 1160.9, 5831, excluded, manual, false), with the was_measured row tinted. Bottom full-width takeaway bar with a 3 px #0F766E left rule.

---

> **REVISION: MERGE→F48** — 'Is it composition or preprocessing?' is exactly the question the co-primary raw/preprocessed arms exist to answer.

### F40 — Is the finding composition, or is it the preprocessing?

**Section:** Methods · **Priority:** supporting · **Type:** two-track flow (one cell set splitting into raw and preprocessed arms, re-converging on a shared status line) over a three-track variant overlay with the intersection and a red 'silently dropped' annotation

**Why this figure exists**
A statistician in the audience will ask one question about every significant band on the next slide: is that chemistry, or is it just that dead cells are brighter — and would the band survive a different baseline? This project answers with two mechanisms that are easy to confuse, so the figure separates them explicitly: the co-primary raw arm shows whether the effect is amplitude or shape, while the *variant intersection* is the actual guard against preprocessing artifacts (`docs/superpowers/specs/2026-07-05-group-stats-permutation-design.md:100-102`: "conclusions reported as robust only where significance holds across preprocessing variants; this, not a raw test, is the guard against preprocessing-driven artifacts"). Without the figure, a talk either over-claims that "we also tested raw, so preprocessing is not driving it" — which is false — or drowns the point in prose. It also carries the incident that gives the claim teeth: a variant named `poly+L2` was built with an unsupported `baseline_method='poly'`, swallowed by a `try/except`, so the robustness number had been computed over 2 variants while the status line said 3 (`RESEARCH_NOTEBOOK.md:8012-8021`).

**The one takeaway**
*The same cells, labels, permutations and seed are run on raw and preprocessed spectra over an identical wavenumber window — but robustness is the intersection across preprocessing variants, and it only counts the variants that actually built.*

**What it must show**

Panel A — co-primary flow (all verified unless flagged):
- One cell set feeding both arms: same `mask_b`, same `n_perm`, same `alpha`, same `seed = 0` (`group_stats_panel.py:206, 230-231`). Cell count on the graphic: `n = [PLACEHOLDER — presenter to supply] cells`.
- PREPROCESSED arm operator chain, from `configs/config.yaml:50-75`: despike (Whitaker–Hayes, threshold 7.0) → crop `[370.0, 3100.0] cm⁻¹` → arPLS baseline (λ = 1×10⁶) → Savitzky–Golay (window 9, polyorder 3) → L2 normalisation.
- RAW arm built by one pure function, `coprimary.raw_coprimary_matrix(br, cell_ids, wn_window, background)` (`src/raman/analysis/coprimary.py:41`), extracted after the block had been copy-pasted into three Qt worker closures and drifted (`coprimary.py:1-18`).
- The id→row join guarantee, verbatim: `if any(r is None for r in rows): return None` (`coprimary.py:55-56`) — a missing cell id degrades the arm, it never mispairs a row.
- The identical-window guarantee: raw is cropped to the preprocessed axis by `searchsorted` (max-inclusive) (`coprimary.py:62-67`); the blank spectrum is subtracted *before* the crop (`coprimary.py:59-61`).
- Test parameters shared by both arms: `permutation_test(X, mask_b, n_perm = 5000, alpha = 0.05, seed = 0)`; correction selectable as `Max-stat FWER` / `Permutation-FDR` / `Raw p` (`group_stats_panel.py:40-47, 206`). Defaults shown are the widget defaults, not a pinned dataset.
- The gate that fires when the axes are not identical (`group_stats_panel.py:257-261`).
- Raw-arm provenance string, verbatim from `src/raman/core/provenance.py:27`: `RAW_ARM_NOTE = "none (raw intensities - no baseline, denoise, or normalization)"`.

Panel B — variant intersection and the incident:
- The three shipped variants, exact names: `arpls+L2`, `arpls, no-L2`, `imodpoly+L2` (`group_stats_panel.py:155-156`).
- Same seed for every variant so the label permutations are identical across them (`group_stats.py:366-368`).
- The intersection is strict: `np.logical_and.reduce(masks)` over the chosen correction (`group_stats.py:378-389`).
- The dropped fourth track: `poly+L2`, built with `baseline_method='poly'`, which is not supported (valid set, verified at `src/raman/imaging/preprocess.py:34-36`: `airpls / arpls / asls / aspls / imodpoly / modpoly`); `_variant_factories` wrapped construction in `try/except`, so it vanished and the analysis ran on 2 variants, not 3 (`RESEARCH_NOTEBOOK.md:8012-8016`).
- The fix: the drop path now logs a warning (`group_stats_panel.py:158-163`) and `sensitivity_variants` records the per-variant preprocessing in every saved stamp (`group_stats_panel.py:408-412`; `provenance.py:48-73`).
- The rendered robustness sentence (`group_stats_panel.py:293-303`, thresholds from `ask_summary.py:63-75`).
- All significance patterns drawn in Panel B are illustrative → must carry `SCHEMATIC — NOT MEASURED`. Every count in the figure is `[PLACEHOLDER — presenter to supply]`.

**Layout**
Two stacked full-width panels; reading order is strictly top → bottom.

*Panel A* (`A` label top-left outside the box), body y = 1.30–3.90 in, full live width 12.23 in, `PANEL` fill, 1 px `RULE` border.
- Left third (x 0.55–3.10 in): a single box, `Same cells · same labels · same permutations`, containing four cell glyphs in a row (0.30 in wide each) and, beneath, ANNOTATION mono `mask_b · n_perm = 5000 · α = 0.05 · seed = 0` and `n = [PLACEHOLDER — presenter to supply] cells`.
- Two dataflow arrows fan right to two lanes, each 0.95 in tall, stacked with a 0.20 in gap, spanning x 3.55–8.90 in.
  - Upper lane `PREPROCESSED — composition (shape)`: a green spectrum sparkline glyph (1.2 × 0.30 in) at the left of the lane, then the operator chain as one LABEL-size line with `→` separators.
  - Lower lane `RAW — amplitude + shape`: the same sparkline glyph, then two ANNOTATION mono lines — the `RAW_ARM_NOTE` string, and `coprimary.raw_coprimary_matrix()  ·  id→row join: any miss → None  ·  blank subtracted, then cropped to the preprocessed window`.
- A `GATE` diamond 0.55 in across at x ≈ 9.35 in, vertically centred between the lanes, containing `Same wavenumber axis?`. PASS arm exits right as a solid `INK` causality arrow into the status strip; REJECT arm exits down as a 2 px dashed `PROBLEM` arrow to a one-line ANNOTATION.
- Status strip: full-panel-width bar 0.42 in tall at the bottom of Panel A (y ≈ 3.35–3.77 in), `PAPER` fill, 1 px `RULE`, containing the literal status text in JetBrains Mono at ANNOTATION size.

*Panel B* (`B` label top-left outside), body y = 4.05–6.55 in, full live width, `PANEL` fill.
- Shared x axis at the bottom of the panel: `Raman shift (cm⁻¹)`, range 370 → 3100, five ticks only: `370 · 1000 · 1800 · 2600 · 3100`. No y axis, no gridlines, no top/right spines.
- Four horizontal tracks above the axis, each 0.34 in tall with 0.10 in gaps, left-labelled in place at LABEL size in the plot's own left gutter (x 0.55–2.05 in), plotting area x 2.20–10.40 in:
  1. `arpls+L2`
  2. `arpls, no-L2`
  3. `imodpoly+L2`
  3b. a half-height (0.17 in) ghost track directly beneath track 3: struck-out `poly+L2`, empty, dashed `PROBLEM` outline, `✕` at its midpoint.
- A 1 px `RULE` separator, then the intersection track (0.40 in, slightly taller): label `∩ significant under ALL variants`, filled only where all three live tracks overlap.
- Right column (x 10.70–12.78 in, above the locator inset): the problem badge + one line, the fix badge + one line, and the rendered robustness sentence wrapped to three lines at ANNOTATION size.
- `SCHEMATIC — NOT MEASURED` in ANNOTATION `INK-2` at the top-right inside Panel B's plotting area.

*Locator inset*: bottom-right, 2.60 × 0.52 in, 18-segment rail, active run = the statistical-testing stages of the MODEL phase, caption `S16–S17 · MODEL` — [PLACEHOLDER — presenter to confirm stage numbers against F19].

*Takeaway strip*: y = 6.65 in, 3 px left rule in `SIG` `#6A3D9A`.

**Color & style application**
- Both arm sparklines are `RAMAN-532` `#17A81A` — motif 4, used as a *glyph* meaning "a spectrum", not plotted data. Both arms green is the point: same physical measurement, two representations.
- The two arms are non-semantic categories, so they are separated by the `NEUTRAL` ladder plus position and direct labels, never by hue: upper lane band `NEUTRAL-1` `#DDE1E7`, lower lane band `PANEL` `#F5F7FA` with a 1.5 px `NEUTRAL-3` `#98A1AC` left accent bar. Lane names carry the meaning.
- Significant blocks in every track and in the intersection: `SIG` `#6A3D9A`, solid fill. Non-significant stretches: `NS` `#BFC6CF`, 1 px `NEUTRAL-3` outline, unfilled. Redundant encoding: filled vs open, plus the direct track label.
- Cell glyphs: motif 1 — 2 px `CELL-EDGE` `#E8B10A` stroke, `BF` fill `#E9EBEE`, Huh7 near-circular aspect ≈ 1.1.
- Gate: motif 10 — `GATE` diamond, `INK` `#1F2937` outline, `PANEL` fill; PASS arm solid `INK`; REJECT arm 2 px dashed `PROBLEM` `#C0392B` with `✕`.
- The dropped `poly+L2` track and its badge are the only crimson objects: motif 8 problem badge (0.26 in filled `#C0392B` rounded square, white `!`) plus a struck-through ghost track. Per the deuteranopia rule, crimson appears here only as a badge and a struck-out element, never as a same-shape sibling of a green mark, and never on the same axes as the green sparklines (different panel).
- Fix: motif 9 — 0.26 in filled `FIX` `#0F766E` chip with a white `✓` and the word `FIXED` in ANNOTATION caps.
- Dataflow arrows 2 px solid `INK-2` `#5B6572` with open 30° V-heads; causality arrows 2 px solid `INK` with filled triangular heads. Machine strings (`RAW_ARM_NOTE`, function signatures, variant names, the status line) in JetBrains Mono; everything else Inter.
- No gradients, no shadows, no legend — every track and lane is labelled in place.

**Annotations & callouts**
- Title: `Is the finding composition, or is it the preprocessing?`
- Section tag (right, ANNOTATION caps): `METHODS` · Figure ID: `F40`
- Panel A heading: `Co-primary: both arms, one set of permutations`
- Cell-set box: `Same cells · same labels · same permutations` / `mask_b · n_perm = 5000 · α = 0.05 · seed = 0` / `n = [PLACEHOLDER — presenter to supply] cells`
- Upper lane: `PREPROCESSED — composition (shape)` / `despike → crop 370–3100 cm⁻¹ → arPLS (λ = 1×10⁶) → Savitzky–Golay (9, 3) → L2`
- Lower lane: `RAW — amplitude + shape` / `RAW_ARM_NOTE = "none (raw intensities - no baseline, denoise, or normalization)"` / `coprimary.raw_coprimary_matrix() · id→row join: any miss → None · blank subtracted, then cropped to the preprocessed window`
- Between the lanes: `Both arms: permutation_test(X, mask_b, …, seed = 0) — group_stats.py`
- Gate: `Same wavenumber axis?` · PASS arm: `PASS` · REJECT arm: `REJECT → (raw/preproc wavenumber axes differ — not per-wn comparable)`
- Status strip (mono): `Preprocessed: [PLACEHOLDER] sig · Raw: [PLACEHOLDER] sig · agree on [PLACEHOLDER]  ·  robust across 3 preproc variants: [PLACEHOLDER]`
- Panel B heading: `Robustness = the intersection, not the raw arm`
- Track labels: `arpls+L2` · `arpls, no-L2` · `imodpoly+L2` · struck: `poly+L2`
- Intersection label: `∩ significant under ALL variants — np.logical_and.reduce(masks)`
- Under the axis: `same seed for every variant — differences are preprocessing, not RNG`
- Problem badge line: `poly+L2 silently dropped — 'poly' is not a supported baseline; the try/except ate it, so robustness ran on 2 of 3 variants`
- Fix badge line: `FIXED — third variant is imodpoly+L2; the drop path now warns and sensitivity_variants records which variants actually built`
- Right column sentence: `Robustness: [PLACEHOLDER] of [PLACEHOLDER] significant bands hold under all 3 preprocessing variants — [robust / partly robust / not robust].`
- In-plot: `SCHEMATIC — NOT MEASURED`
- Locator caption: `S16–S17 · MODEL` [PLACEHOLDER — presenter to confirm against F19]
- Takeaway: `Raw and preprocessed are reported on identical cells and an identical window — but the guard against preprocessing artifacts is the variant intersection, and only variants that actually built count.`

**Deliberately omitted**
- The Δ-spectrum plots themselves — this figure is about the design of the comparison, not its result (they are their own figure).
- Correction mathematics (max-stat FWER vs permutation-FDR) — named in the status line, explained elsewhere.
- The `ctx is not None` gating of the raw join and the `Raw: n/a (no band_results loaded)` branch — a second gate would double the panel's object count for a rarely-seen path.
- The `full_X` / `full_wn` uncropped retention path that feeds the sensitivity variants — an implementation detail that adds an arrow without changing the claim.
- The `raw_broad` interpretation helper (`ask_summary.py:47-60`) — belongs on the interpretation slide, not the design slide.

**Data / assets needed**
- Real counts for every `[PLACEHOLDER]`: from a saved Group-Stats stamp, i.e. `_state["group_stats_result"]` inside a session file — the `sensitivity_agreement` array (count of True), the preprocessed and raw significance counts, `n_a` / `n_b`, and `sensitivity_variants` (written at `src/raman/analysis/group_stats_panel.py:393-412`). Presenter must supply; nothing in the repo pins a dataset result.
- Optionally the literal status-line text from a real run of Results → Group Stats with `Sensitivity across preprocessing variants` checked.
- The illustrative significance patterns in Panel B may be drawn by hand (they are labelled `SCHEMATIC — NOT MEASURED`); if real masks are used instead, drop that label and cite the session.
- Everything else — operator chain, variant names, function names, the incident — is verified in-repo and needs no export.

**Prompt for a graphics AI**
Draw a flat, 16:9, 13.333×7.5 in vector figure, white `#FFFFFF` background, Inter type, machine strings in JetBrains Mono, no shadows or gradients. Title top-left, 28 pt: "Is the finding composition, or is it the preprocessing?"; right-aligned small caps "METHODS" and "F40". Panel A (top half, light `#F5F7FA` box): a left box "Same cells · same labels · same permutations" holding four small yellow-outlined (`#E8B10A`) grey-filled (`#E9EBEE`) cell blobs, with two grey `#5B6572` arrows fanning right into two stacked lanes. Upper lane "PREPROCESSED — composition (shape)" on `#DDE1E7`; lower lane "RAW — amplitude + shape" on `#F5F7FA`. Each lane starts with a small green `#17A81A` spectrum squiggle. Between them: "Both arms: permutation_test(X, mask_b, …, seed = 0)". A dark-outlined diamond "Same wavenumber axis?" leads right into a full-width mono status bar. Panel B (bottom half): four labelled horizontal tracks — "arpls+L2", "arpls, no-L2", "imodpoly+L2", and a struck-out dashed crimson `#C0392B` ghost track "poly+L2" with a ✕ — over one axis "Raman shift (cm⁻¹)" ticked 370, 1000, 1800, 2600, 3100. Significant stretches are purple `#6A3D9A` blocks; non-significant are open `#BFC6CF` outlines. Below, an "∩ significant under ALL variants" track filled only where all three overlap. Right side: a crimson "!" badge and a teal `#0F766E` "✓ FIXED" chip with one line each. Bottom strip: a 3 px purple rule then the takeaway sentence in bold.

---

> **REVISION: MERGE→F67** — Stain-artifact gate appeared four times. F67 is the only telling with a distinct claim (mask derived inside CV folds, frozen crop order). F17 is an experiment card for a screen never run; F41 is F47+F67 repeated in Methods.

### F41 — Proving the model is not reading the stain

**Section:** Methods · **Priority:** supporting · **Type:** two-stage figure: a wavenumber axis coloured into the four verdict states above the locked five-step recipe, with a red X on the normalize-then-crop alternative

**Why this figure exists**
The platform's whole premise is that a label-free Raman spectrum predicts a fluorescent readout — so the first question any sceptic in the room asks is "isn't the model just reading the stain's own Raman signature?" If it is, the model is worthless at deployment, where cells are unstained. This figure answers with a standing procedure rather than an assurance: every stain is screened over the entire spectrum by two *different* tests, because "we found no significant difference" is not evidence of absence, and the fourth verdict — underpowered — exists precisely so a thin dataset can never be silently reported as clean. It then shows the non-obvious engineering consequence: if bands ever do have to be removed, the order of baseline / crop / normalise is itself part of the science, since normalising before cropping divides every retained column by a norm that still carries the artifact's energy — a wrong-prediction failure that raises no error. Without this slide the presenter is asserting cleanliness; with it, cleanliness is a measured, pre-registered verdict.

**The one takeaway**
*Every stain is screened by two independent tests with four possible verdicts — including "underpowered", never silently "clean" — and if bands must be cropped, a frozen order guarantees the artifact cannot leak back through the normalisation.*

**What it must show**

- **Panel A — the axis being screened.** Raman shift, 370–3100 cm⁻¹, which is the single contiguous crop the pipeline applies: `crop_range = (370.0, 3100.0)` keeping **668 of 1024** native CCD channels, no decimation or resampling anywhere (`configs/config.yaml:60`; `RESEARCH_NOTEBOOK.md:2213-2217`). Axis label literally `Raman shift (cm⁻¹)`; a second-line annotation `668 tested wavenumbers (n wavenumbers), ~4 cm⁻¹ per channel`.
- **Panel A — the two tests, named as the two axes of a 2×2.** Detection = two-tailed permutation test, default **N = 10,000** shuffles, scored with **permutation-FDR** (`group_stats.permutation_test(..., n_perm=10000)` → `PermResult.fdr_sig`, `src/raman/analysis/group_stats.py:146, :40`), deliberately *not* the conservative max-stat FWER because "a retained artifact poisons every downstream prediction, a wrongly cropped band only loses a little signal" (`docs/superpowers/specs/2026-07-15-ml-tab-design.md:156`). Certification = per-wavenumber **TOST equivalence via the bootstrap Δ-CI** (`group_stats.equivalence_test`, default `n_boot = 2000`, `alpha = 0.05` → a **90 % CI (level = 1 − 2α)**; equivalent where `ci_lo > −margin and ci_hi < margin`, `group_stats.py:224-296`).
- **Panel A — the four verdict states, labelled in words**, exactly: `Certified clean` · `Artifact confirmed — crop candidate` · `Negligible difference — do not crop` · `Underpowered — inconclusive, needs more cells` (`ml-tab-design.md:160`).
- **Panel A — the margin chip.** `Δ = 0.2 × per-wavenumber biological SD — pre-registered, never tuned to results` (`ml-tab-design.md:158`). In code this is `margin=0.2, margin_kind="cohens_d"`, i.e. the half-width is 0.2 × the pooled within-group SD at that wavenumber, in post-preprocessing L2-normalised units (`group_stats.py:224-283`).
- **Panel A — the verdict strip is illustrative.** No stain has been run through this gate yet, so the strip carries `SCHEMATIC — NOT MEASURED` in-plot and the expected-outcome line stays framed as a prediction: Fixable Blue is UV-excited (~350 nm ex / ~450 nm em), spectrally separate from 532 nm Raman, so the expectation is *certified clean, empty mask — demonstrated, not assumed* (`ml-tab-design.md:160`). The actual per-state coverage is `[PLACEHOLDER — presenter to supply]`.
- **Panel B — the five steps, in order** (`ml-tab-design.md:164-169`): **1** resample onto the canonical wavenumber grid · **2** arPLS baseline on the **full, contiguous** axis with the flagged band down-weighted, then subtract (never per-segment fits) · **3** crop the flagged columns · **4** L2-normalise over the **retained** columns only, one shared scalar · **5** predict. The instantiated operator values in the shipping preprocessor are `arPLS λ = 1×10⁶` and `Savitzky–Golay (window 9, order 3)` (`configs/config.yaml:65, :71-72`).
- **Panel B — the freeze.** All five steps live inside one fitted preprocessor + mask object "so a caller cannot reorder or forget them → train and inference are identical by construction"; the mask is stored as **physical cm⁻¹ intervals, never column indices**, and the object carries a **sha256 fingerprint** (axis + kept bounds + baseline/norm params + aggregation operator) on which `predict()` **refuses on mismatch** (`ml-tab-design.md:171, :173`).
- **Panel B — the forbidden variant**, struck out: normalise-then-crop, with the verbatim reason "every retained column divided by a norm still containing the artifact's energy — the exact leak this recipe prevents" (`ml-tab-design.md:168`).
- **Build status, stated honestly.** The two statistical primitives are **built and unit-tested** (`src/raman/analysis/group_stats.py`, `test_group_stats.py`), and the crop-before-normalise invariant is **already enforced** in the shipping transform (`src/raman/imaging/preprocess.py` — `transform()` runs crop → despike → arPLS → Savitzky–Golay → L2). The per-stain gate and the fitted preprocessor+mask object are **specified, not built** — there is no `src/raman/ml` package and no stain-artifact module in `src/`. Panel B therefore carries the vertical-hatch BUILD-STATUS stripe.

**Layout**

Single canvas 13.333 × 7.5 in. Title band top-left; `F41` mono top-right above the `METHODS` tag.

**Panel A** — full live width (12.23 in), y = 1.30 → 3.60 in (≈44 % of the body). Inside it, left-to-right at the top: a **spectrum sparkline** (§6.4 motif, 1.5 px `RAMAN-532`, aspect 4:1, no axis box) spanning x = 0.55 → 9.00 in, height 0.45 in, as the stand-in for "a spectrum". Directly beneath it and sharing its x-extent, the **verdict strip**: one bar 0.42 in tall, x = 0.55 → 9.00 in, divided along the wavenumber axis into ~6 segments coloured by verdict — a dominant certified-clean run, one narrow artifact-confirmed segment, one negligible-difference segment, one underpowered segment. Below the strip, the axis line only (no box, no gridlines), ticks and labels at **370 · 1000 · 1500 · 2000 · 2500 · 3100**, axis title `Raman shift (cm⁻¹)`. To the right of the strip, x = 9.35 → 12.78 in, the self-legending **2×2 verdict matrix**: rows = detection (`FDR significant` / `not significant`), columns = certification (`CI ⊂ ±Δ` / `CI ⊄ ±Δ`); each of the four cells is filled in that verdict's exact style and holds its verdict name at LABEL size. The matrix *is* the legend — no separate key. The Δ chip sits directly under the matrix.

**Panel B** — full live width, y = 3.90 → 5.90 in (≈38 %). One enclosing container box (`PANEL` fill, 1 px `RULE`) titled `One fitted preprocessor + mask object`. Inside it, a single left-to-right chain of five numbered step boxes, each 2.15 in wide × 0.85 in tall, 0.18 in apart, joined by dataflow arrows. Beneath the chain, inset and right-aligned under steps 3–4, the struck-out wrong-order pair: two smaller boxes `L2-normalise (all columns)` → `Crop` joined by a dashed arrow with a `✕` at its midpoint, plus the one-line reason. A 4 px BUILD-STATUS stripe runs along the container's bottom edge with `SPECIFIED, NOT BUILT` at its bottom-right.

**Locator inset** — bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge 0.10 in above the takeaway strip; 18 segments, six phases, active run inside `MODEL`. Caption `[PLACEHOLDER — presenter to supply] · MODEL` (the S-number must be read off F19).

**Takeaway strip** — y = 6.65 in, 3 px left rule in `SIG` `#6A3D9A`.

Reading order: sparkline → verdict strip → 2×2 matrix → five-step chain → struck-out variant.

**Color & style application**

- Verdict strip and 2×2 cells use the **statistical register only**: `EQUIV` `#E1D8EC` = certified clean (paired with the drawn ±Δ band on the matrix header); `SIG` `#6A3D9A` solid = artifact confirmed; `SIG` fill with a **−45° `EQUIV`-tint hatch** = negligible difference (the −45° angle is the fixed "equivalent-and-significant" hatch in §3, which governs over the 45° mention in §2.3); `INCONCL` = `PANEL` `#F5F7FA` fill with a `NEUTRAL-3` `#98A1AC` **dotted** outline. Four states, four distinct fill treatments — colour never carries it alone.
- `RAMAN-532` `#17A81A` appears once and only as the spectrum sparkline (§6.4) — the licensed use for "a Raman spectrum / a Raman-derived axis". It never touches a verdict.
- Panel B step boxes: `PANEL` fill, 1 px `RULE` `#C7CDD6`, 4 px left accent bar in `SOFTWARE` `#46618C` (pure, Qt-free compute). Dataflow arrows 2 px `INK-2` `#5B6572`, open 30° V-heads, payload names in ANNOTATION mono.
- The freeze is a **fix badge** (§6.9): 0.26 in `FIX` `#0F766E` rounded square with a white `✓` and `GUARD` in ANNOTATION caps, at the container's top-left.
- The wrong order is a **struck-out path** (§6.7): 2 px `PROBLEM` `#C0392B` dashed arrow, `✕` at midpoint, reason text in `PROBLEM`, preceded by the problem badge (`!`).
- BUILD-STATUS stripe (§6.11): vertical-hatched `NEUTRAL-3` `#98A1AC` = SPECIFIED, NOT BUILT.
- Type: `INK` `#1F2937` for titles/labels, `INK-2` `#5B6572` for units, provenance and the `SCHEMATIC — NOT MEASURED` note. Module names and code identifiers in JetBrains Mono at the surrounding size.
- Green and crimson never encode two arms of one contrast here: green is a single sparkline, crimson is confined to the struck-out path and its badge.

**Annotations & callouts**

- Title: `Proving the model is not reading the stain`
- Panel A head: `A · The two-test gate — run per stain, over the whole spectrum`
- Sparkline label: `Mean spectrum (schematic)`
- Strip in-plot note: `SCHEMATIC — NOT MEASURED`
- Axis title: `Raman shift (cm⁻¹)`; sub-note: `668 tested wavenumbers (n wavenumbers) · crop 370–3100 cm⁻¹ · ~4 cm⁻¹ per channel`
- Matrix row header: `Detection — permutation test, N = 10,000 shuffles, permutation-FDR`
- Matrix column header: `Certification — TOST equivalence, bootstrap Δ-CI (90 %, n_boot = 2,000)`
- Cell texts: `Certified clean` · `Artifact confirmed — crop candidate` · `Negligible difference — do not crop` · `Underpowered — inconclusive, needs more cells · never silently called clean`
- Δ chip: `Δ = 0.2 × per-wavenumber biological SD — pre-registered, never tuned`
- Panel A footnote: `A non-significant detection test alone cannot establish absence. Expected for Fixable Blue (350 nm ex / 450 nm em, spectrally separate from 532 nm): certified clean — demonstrated, not assumed.`
- Panel B head: `B · If an artifact is confirmed — the frozen order`
- Container label: `One fitted preprocessor + mask object · mask = cm⁻¹ intervals, never column indices · sha256 fingerprint · predict() refuses on axis mismatch`
- Fix badge: `✓ GUARD`
- Steps: `1 Resample onto the canonical grid` · `2 arPLS baseline on the FULL contiguous axis, flagged band down-weighted (λ = 1×10⁶)` · `3 Crop the flagged columns` · `4 L2-normalise over RETAINED columns only (one shared scalar)` · `5 Predict`
- Struck-out pair: `L2-normalise (all columns)` → `Crop` with `✕ Never normalize-then-crop`
- Reason line: `Every retained column is divided by a norm that still contains the artifact's energy — wrong predictions, no error message.`
- Build stripe caption: `SPECIFIED, NOT BUILT`
- Provenance line (ANNOTATION, bottom-left of Panel B): `Tests built: group_stats.py · crop-before-normalise already enforced in preprocess.py · gate + mask object specified only`
- Takeaway: `Cleanliness is a measured verdict with an "underpowered" option — and a frozen crop-then-normalise order is what keeps a confirmed artifact from leaking back in.`

**Deliberately omitted**

- The confound-residualization and gradient-reversal arms — they are gated on ≥2 batches and belong to a separate figure.
- The retired "flagged **and** used by SHAP" crop rule — a second story, and its retirement needs its own slide.
- The nested-crop honesty test and random-band negative control — CV-hygiene detail, speaker notes.
- Despike and Savitzky–Golay as separate boxes — they are unchanged by the mask and would push Panel B past five steps.
- Any p-value ladder or asterisks — the verdict states already encode significance with its interval.

**Data / assets needed**

None measured; the figure is schematic by necessity because the gate has not been run. Verified text and numbers come from `docs/superpowers/specs/2026-07-15-ml-tab-design.md:151-181`, `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md:480-498`, `src/raman/analysis/group_stats.py:34-70, 146, 224-296`, `src/raman/imaging/preprocess.py:10-17 and transform()`, `configs/config.yaml:58-76`, `RESEARCH_NOTEBOOK.md:2213-2217`. The presenter must supply: the locator inset's S-number from F19, and — once the gate is run on real stained/unstained controls — the real per-state coverage and the realised Δ, both currently `[PLACEHOLDER — presenter to supply]`.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide figure, white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left "Proving the model is not reading the stain" in `#1F2937`; "F41" and "METHODS" top-right in `#5B6572`. Upper half: a thin green `#17A81A` spectrum squiggle above a horizontal verdict bar spanning a Raman-shift axis labelled "Raman shift (cm⁻¹)" with ticks 370, 1000, 1500, 2000, 2500, 3100. Segment the bar into four styles: pale lilac `#E1D8EC` (certified clean, dominant), solid purple `#6A3D9A` (artifact confirmed), purple with −45° pale-lilac hatch (negligible difference), and `#F5F7FA` with a dotted `#98A1AC` outline (underpowered). Print "SCHEMATIC — NOT MEASURED" inside the bar in `#5B6572`. At the right, a 2×2 matrix using those same four fills, rows "FDR significant / not significant", columns "CI ⊂ ±Δ / CI ⊄ ±Δ", each cell naming its verdict. Lower half: one bordered container holding five numbered boxes left to right — Resample, arPLS baseline (full contiguous axis), Crop flagged columns, L2-normalise retained columns, Predict — each `#F5F7FA` with a 4 px `#46618C` left bar, joined by grey `#5B6572` arrows, plus a teal `#0F766E` "✓ GUARD" chip. Beneath, a crimson `#C0392B` dashed arrow with an ✕ struck through "L2-normalise (all columns) → Crop".

---

### G03 — Validating the ground truth: the controls the viability label has never been given

**Section:** Methods (adjacent to F31/F32/F33) · **Priority:** core · **Type:** two-panel validation ledger — the measured per-cell fluorescence axis with two empty (unmeasured) anchor slots beneath it, beside a four-row "what would validate it" ledger with status badges

**Why this figure exists**

F31 establishes that the stain is *spectrally* independent of the 532 nm Raman, and the notebook draws the strong conclusion from it — "the Live/Dead fluorescence is a clean, independent viability label" (`RESEARCH_NOTEBOOK.md`, entry **2026-07-05 “Correction: the Live/Dead stain does NOT confound the 532 nm Raman”**, ≈ line 9772). That sentence proves non-circularity; it does **not** prove the scalar measures viability. Those are different claims, and the deck currently ships the second one on the strength of the first. Every ML number in the ML section is scored against this one scalar: continuous Spearman ρ ≈ 0.42, binary ROC-AUC ≈ 0.69 at a class balance the experiment's own docstring records as "~7% positive" (`experiments/livedead_ml_experiment.py:19-20`; `experiments/README.md`). Two figures already indict the target from opposite sides — F57 shows it is a whole-cell mask mean over ≈500× more area than the laser sampled (a noise floor built into the label), and F99 shows the flat-field correction rescales cells ±30–50 % by position, with raw-vs-corrected ρ ≈ 0.44 and about two-thirds of the top-*k* "dead" set changing membership (`RESEARCH_NOTEBOOK.md`, entry **2026-07-14 “Per-point fluorescence co-localization”**, ≈ lines 4314–4320). So the label is noisy *and* unstable, and no control has ever pinned it to viability.

The absence is recorded, in the operator's own words, and it is specific: "the dead population remains a **continuous bright tail, not a bimodal shoulder** … LIVE/DEAD Fixable Blue on a mostly-live pHDF culture, with modest live-vs-background contrast (~1.2×) and **no dead-cell control** … A defensible threshold needs a dead control (heat- or ethanol-killed coverslip imaged identically); absent that, the gate is a judgment call anchored on cell morphology in the bright-field overlay" (`RESEARCH_NOTEBOOK.md`, entry **2026-07-03 “FL viability tools: local flat-field, log axis, and an honest limit”**, ≈ lines 10977–10984). The plate design already carries the negative control as physical material — columns 1 and 4 are unstained (`docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md:19, :34`) — but that arm is scoped as the *Raman* stain-artifact baseline, and the plate cannot currently enforce it (`docs/superpowers/planning-gaps-and-decisions.md:130`, gap 21: "Unstained-control well-group not enforced in plate design … can't retrofit"). A grep of the ML tab spec and the plate/ML program plan finds a standing two-test gate that validates the *input* (stained vs unstained Raman, `2026-07-15-ml-tab-design.md:153-162`) and **no task anywhere that validates the target**.

The asymmetry is the sharpest way to say it: on the Raman side every visit measures its own blanks and a named round with no blanks of its own returns `None` rather than borrow another round's (`src/raman/imaging/background.py:24-35`). On the fluorescence side there is no blank, no unstained frame, no killed reference, and not even an exposure or gain value persisted in the session — so "imaged identically" is, today, an unverifiable claim. Without this figure the deck reports an AUC against an uncalibrated ruler, and a sceptical reviewer's obvious question — *is 0.69 a weak model or a weak label?* — has no slide to land on.

**The one takeaway**

*The viability label has no measured floor, no measured ceiling and no second opinion — so a model scored against it cannot be told apart from a bad label.*

**What it must show**

**Panel A — the label as it stands, on one axis.**

- **The measured distribution.** A **20-bin** histogram of the per-cell fluorescence readout — 20 bins is the app's own binning, `np.histogram(v, bins=20)` (`src/raman/app/explore_window.py:839`). x = `Per-cell fluorescence (flat-field-corrected outline mean, camera counts)`, y = `Cell count (n cells)`. **Linear axis, not log:** the "Log fluorescence axis" toggle was removed at operator request and the axis is now always linear (`explore_window.py:504-512`, `_fl_log_x`/`_fl_log_y` are constant-`False` predicates). If a log rendering is wanted, it must be produced offline in matplotlib from the exported per-cell values, never screenshotted from the app.
- **The shape to draw:** one population with a long bright tail, no bimodal shoulder (the 2026-07-03 entry, ≈ lines 10977–10978). Bar heights and tick values are **[PLACEHOLDER — presenter to supply]** except the saturation ceiling; do not invent counts or intensity values.
- **What the readout is, in one provenance line:** the shipped per-cell `fl` scalar is *exactly* the flat-field-corrected outline mean (`estimate_flatfield` → `correct_readouts`), stored-vs-corrected ρ = 1.000; `fl_raw` preserves the uncorrected twin (the 2026-07-14 per-point FL entry, ≈ line 4314; `src/raman/imaging/fl_channels.py:479-503`).
- **The gate line**, drawn as a vertical rule across the histogram, labelled with what it actually is: a user-set threshold stored at `_state['fl']['gates'][cid]['thresholds'][0]` (`explore_window.py:288-296`), and a judgement call by the notebook's own admission. Its numeric value is **[PLACEHOLDER — presenter to supply]** (it is per-session, in the session's `fl_gates.json`). The recorded prevalence at that gate on this session is **≈7 % positive** — that number is verified as a code comment describing the run, not re-derived here.
- **The saturation hairline at `65 535`** — the brightest cells clip at the 16-bit ceiling and the recommended fix was "lower exposure/gain" (the 2026-07-02 flat-field entry, ≈ lines 11043–11044). A clipped ceiling is itself a reason a killed control matters: the top of the axis is censored.
- **The two empty anchor slots — the graphic's whole point.** Beneath the axis, two `BLANK` (unfilled, dashed) rectangles, each with a **double-headed extent arrow spanning the full width of the axis**, meaning "this quantity is unconstrained anywhere along this axis":
  1. `Unstained floor — autofluorescence + substrate, NOT MEASURED`. Rationale to print in one line: cellular autofluorescence and substrate background in the blue channel have never been imaged on this platform. Note the trap that makes it non-obvious: with live-vs-background contrast of only ~1.2× (2026-07-03 entry ≈ line 10979; 2026-07-02 entry ≈ line 11044), the floor could plausibly sit *inside* the live population rather than below it — which is exactly why it must be measured rather than assumed.
  2. `Killed-cell ceiling — heat- or ethanol-killed coverslip imaged identically, NOT MEASURED` (2026-07-03 entry, ≈ lines 10982–10984 — naming that exact experiment).
- **The instability chip**, one line: `Flat-field correction rescales cells ±30–50 % by position · raw vs corrected ρ = 0.44 · ~⅔ of the top-k "dead" set changes membership · not a size effect (corr with cell area = −0.09)` (`RESEARCH_NOTEBOOK.md`, entry **2026-07-14 “Per-point fluorescence co-localization”**, ≈ lines 4314–4320). Cross-reference F99 by figure number only; do not redraw its tilt scatter.
- **The asymmetry line**, with a `FIX` chip on the Raman half and an `OPEN` badge on the FL half: `Raman: blanks measured every visit, never pooled across visits (background.py:24-35) · Fluorescence: no blank, no unstained frame, no exposure/gain recorded in the session`. The last clause is a verified absence — no exposure or gain key exists in `session_io.py` or `app_state.py`'s FL payload; what is persisted is the FL image bytes, the rotation, the flat-field on/off + method, and the per-channel provenance `{"applied", "method"}` (`session_io.py:1035-1054`; `targeting_segmentation.py:509-519`).

**Panel B — the four-row ledger, "what would validate the label".** Each row: a status badge, a one-line protocol, and where it stands in the repo.

1. **Negative control — unstained cells, identical acquisition.** Status `OPEN`. Protocol: image an unstained coverslip in the same blue channel at the same exposure/gain and compute the same per-cell readout; its distribution is the autofluorescence floor. Repo standing: the material already exists in the plate design (columns 1 / 4 unstained, `protocol:19, :34`) but is scoped there as the *Raman* stain-artifact baseline; the plate cannot enforce an unstained well-group (gap 21, `planning-gaps-and-decisions.md:130`, disposition PLAN — a design-time warning, not built). Structural note: one session holds exactly one BF + one FL field of view — `validate_fl_dims` raises `ValueError` unless FL `(H, W)` equals BF `(H, W)`, "they must be the same field of view" (`fl_channels.py:50-58`) — so a control coverslip cannot be loaded alongside the sample. It has to be a **separate well**, which is what the Experiment container is for (`src/raman/session/experiment.py`, 24-well `A1..D6`, one `WellHandle` per sample) — built in memory, with the on-disk index still M3 and no cross-well FL comparison anywhere.
2. **Positive control — a known-dead population.** Status `OPEN`. Protocol, verbatim from the notebook: a heat- or ethanol-killed coverslip imaged identically (2026-07-03 entry, ≈ lines 10982–10984). Second, weaker-but-already-designed source: the plate's Live/Dead columns 3 / 6 exist precisely because H₂O₂ both senesces and kills (`protocol:36`), and the Phase-0 dose-find pilot reads out viability at 0 / 50 / 100 / 200 / 400 µM (`protocol:104-110`) — the 400 µM arm is the nearest thing to a designed kill. Whether that plate has been run is **[PLACEHOLDER — presenter to supply]**; it is dated *planned* 2026-06-29 and no notebook entry records its execution.
3. **Separation — the distribution once the axis has two anchors.** Status `PARTLY` (the distribution exists; the anchors do not). What changes: with a measured floor and ceiling the gate stops being a judgement call, and the app **already supports the honest version** — `assign_groups` accepts two thresholds and yields "0/1/2 (a negative / uncertain / positive gray zone)" (`fl_channels.py:208-222`). This row states a mechanism, not a predicted result: draw no expected bimodal curve here.
4. **Orthogonal comparator — a second opinion on the same cells.** Status `OPEN`, with three sub-lines, one of them struck out:
   - *Per-cell brightfield morphology* (area, elongation, solidity, circularity are already computed per cell — `src/raman/imaging/cell_geometry.py:219-225`, surfaced as `morphometrics` in `src/raman/analysis/point_provenance.py:79`) — **drawn as a struck-out path**: it is the same modality, it is the operator's existing informal anchor ("cell morphology in the bright-field overlay", 2026-07-03 entry ≈ line 10984), and — decisively — cell area is already the ML baseline's *morphology-only control* (`experiments/livedead_ml_experiment.py`, `experiments/README.md`). Validating the label with the control the model is measured against is circular. Reason label on the struck path: `same modality — and area is already the ML control`.
   - *A second, spectrally distinct per-cell viability readout co-imaged on the same cells* — currently blocked by the reagent set: "All stains are blue → one stain per coverslip. You cannot co-stain senescence + Live/Dead on the same cell" (`protocol:40`). Which assay would clear that constraint is **[PLACEHOLDER — presenter to supply]**.
   - *Condition-level dose-response* — dead fraction per dose from the Live/Dead columns (`protocol:160`, "threshold viability → record the dead fraction for that dose/day") against the row doses **0 / 50 / 100 / 200 µM** (`protocol:17`). Not per-cell, but a monotone dead fraction across a designed dose axis is real corroboration and needs no new reagent. Draw as a small empty axes frame with the four dose ticks labelled and **no data points**, in `BLANK`.

**Flagged, and not to be drawn as fact:**

- Any position for the floor or the ceiling on the x axis. The slots are unconstrained by construction; that is the finding.
- Any expected shape for a validated distribution. F99 already owns the ghosted "what a killed-cell control would add" second mode; G03 must not draw a second hump.
- The dye's mechanism beyond what the repo records — the protocol's own wording is "the fixable dye stains based on membrane integrity in live cells" (`protocol:134`), and the direction (dead = bright) is established by usage, not by a datasheet in this repo: the positive class is `FL > gate` and the bright end is called the "top-k dead set". Print the direction as `dead = bright (by the gate's own convention)`.
- Whether the 2026-07-02/03 FL entries and Session 21 are the same coverslip. They plausibly are — Session 21's well is `HDF7_2D_26` (notebook ≈ line 1956) and the FL images in the earlier entries are named `HDF7_2D_26_*` (notebook ≈ line 10999) — but the presenter must confirm before merging the two eras' numbers on one panel. Note that the CV cascade quoted in the 2026-07-03 entry (32.6 % → 15.6 % → ~4 %) is a *different* measurement from Session 21's `0.51 → 0.26`; do not put both on this figure.
- Exposure and gain: not persisted. `[PLACEHOLDER — presenter to supply]` if the figure needs to assert identical acquisition.

**Layout**

Canvas 13.333 × 7.5 in, 12-column grid, **8 + 4 split**.

- **TITLE band** (y 0.45–1.20 in): title at the left margin, one line, TITLE 28 pt / 600. Right-aligned section tag `METHODS` in ANNOTATION caps, `INK-2`. `G03` in ANNOTATION mono `INK-2` directly above it at the right margin.
- **Panel A** — columns 1–8 (x 0.55 → 7.13 in), y 1.30 → 6.10 in. ≈ 54 % of body area. Panel letter `A` at its top-left, outside the box, offset 0.10 in left / 0.02 in up.
  - *Histogram block*, y 1.55 → 3.85 in inside the panel padding: 20 bars, bottom and left spines only, no gridlines, no boxed frame. One unimodal mass toward the left with a thinning right tail reaching the panel's right edge.
  - *Gate line*: a full-height vertical rule through the histogram, placed roughly three-quarters of the way along the axis (its true position is a placeholder). Its label sits above the plot area, right-aligned to the line, two ANNOTATION lines.
  - *Saturation hairline*: a dotted vertical at the far right edge of the axis with `65 535` set horizontally above it.
  - *Anchor slots*, y 4.15 → 5.55 in: two stacked rows, each 0.55 in tall, spanning the **full width of the histogram's x axis** so the reader sees they are on the same scale. Each row = a dashed unfilled rectangle with its title inside at LABEL, and a dashed double-headed extent arrow running the rectangle's full width with `position unknown` at its midpoint in ANNOTATION. Row 1 = the unstained floor, row 2 = the killed ceiling.
  - *Instability chip*: one ANNOTATION line along the panel's bottom inside the padding, preceded by a problem badge.
- **Panel B** — columns 9–12 (x 7.43 → 12.78 in), y 1.30 → 6.10 in. ≈ 30 % of body area. Panel letter `B`. Heading `What would validate it` at HEAD inside the top padding. Four rows, each 1.05 in tall, separated by 1 px `RULE` hairlines; row internals: a 0.26 in status badge at the left, the row title at LABEL beside it, then one or two ANNOTATION lines of protocol/repo standing. Row 4 carries the small empty dose axes (1.30 × 0.55 in, four ticks `0 · 50 · 100 · 200`, x label `H₂O₂ dose (µM)`, y label `Dead fraction (fraction, 0–1)`) at its right, and the struck-out morphology sub-line at its left.
- **Asymmetry line** — full live width, y ≈ 6.14 – 6.34 in, one ANNOTATION line: a `FIX` chip, the Raman clause, a `·` separator, an `OPEN` badge, the fluorescence clause.
- **LOCATOR INSET** — bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y 6.55 in. Standard 18-segment rail, phases `BENCH · REGISTER · PLAN · ACQUIRE · RE-JOIN · MODEL`. The label is *created* at `S03 Stain + fix` / `S04 BF + FL image` and *quantified* at `S08 FL readouts`, so fill segments **S03, S04 and S08**, draw the 1 px `INK` outline around the whole S03–S08 span, and caption `S03–S08 · BENCH → REGISTER`. Reconcile against F19's master rail; **F19 wins if the indices differ.**
- **TAKEAWAY strip** — full width, y 6.65 → 7.10 in, 3 px left rule, HEAD 20 pt / 600.

Reading order: the histogram → down into the two empty slots → right into the ledger → the asymmetry line → the takeaway. The silhouette that must survive the 3 m test: one filled distribution sitting above **two empty dashed boxes**, with a ledger of badges to the right. Emptiness is the shape of the argument.

**Color & style application**

- Canvas `PAPER` `#FFFFFF`; both panels `PANEL` `#F5F7FA` with 1 px `RULE` `#C7CDD6` borders, inner padding 0.18 in. No shadows, no rounded cards, no gradients anywhere on this figure (nothing here encodes a continuous variable, so no ramp is licensed).
- **`FL1` `#2E74D9`** — the histogram bars and nothing else. This is the fluorescence channel-1 token used for its exact meaning: per-cell Live/Dead (Fixable Blue) intensity. It is the only saturated hue carrying data on the canvas, which is deliberate — one measured thing, three unmeasured ones.
- **`BLANK`** (no fill, `#5B6572` dashed 1.5 px outline, dash `4,3`) — both anchor slots, the empty dose axes in ledger row 4, and the extent arrows' stroke. §2.2 defines this token as "Blank / negative control / unstained control. Emptiness is the encoding", which is literally what this figure is about. Redundant encoding on every one: unfilled + dashed + the words `NOT MEASURED`.
- **Extent arrows** are drawn 1.5 px `INK-2` `#5B6572` **dashed**, with open V-heads at *both* ends. They are dimension/extent indicators, not dataflow — state that in the annotation (`position unknown`) so they can never be misread as §6.7 dataflow arrows, which are solid with a single head.
- **`PROBLEM` `#C0392B`** — badges only, never a data mark, and never a same-shape sibling of anything: the `OPEN` badges in the ledger use the §6.9 open state (0.26 in rounded square, `PANEL` fill, 1.5 px `PROBLEM` outline, `PROBLEM` `!`), and the instability line gets a solid-filled problem badge. Row 4's morphology sub-line is a **struck-out path** per §6.7: 2 px `PROBLEM` dashed with a `✕` at its midpoint and the reason in ANNOTATION `PROBLEM`.
- **`FIX` `#0F766E`** — exactly one chip, on the Raman half of the asymmetry line, filled with a white `✓` and the word `GUARD`. `FIX` teal and `PROBLEM` crimson co-occur but only as badges with `✓`/`!` glyphs and direct text labels, never as two same-shape marks on one axis; no `NUCLEUS` cyan appears anywhere on this figure, so the teal/cyan collision rule in §2.5 is moot.
- **`NEUTRAL-2` `#BFC6CF` at 50 %** — the `PARTLY` status stripe on ledger row 3 only (the §6.11 partly-built value), with the word `PARTLY` in ANNOTATION caps at the row's right.
- **`INK` `#1F2937`** — axis lines, tick labels, panel letters, row titles, takeaway text. **`INK-2` `#5B6572`** — units, all annotation, the gate line, the saturation hairline, every `[PLACEHOLDER — presenter to supply]` string.
- **Takeaway rule** = 3 px `FL1` `#2E74D9`: the figure's dominant semantic object is the fluorescence label itself. (The crimson badges indict it; they are not its subject.)
- Type: Inter throughout; **JetBrains Mono** only for the literal machine strings that appear — `fl`, `fl_raw`, `mosaic_cells.csv`, `fl_gates.json`, `validate_fl_dims`, `assign_groups`, `background.py`, `cell_geometry.py`, `experiment.py` — each at the size of its surrounding step.
- Colourblind / greyscale check: the only saturated data hue is `FL1` blue; every other distinction is carried by fill state (solid vs unfilled), line style (solid vs dashed vs dotted) and direct text. Same-shape fills in one panel: `FL1` (L* ≈ 50) bars vs nothing else filled — passes the ≥25 L* rule trivially. Badge glyphs `!` / `✓` carry the crimson/teal distinction without hue.
- Dark variant: swap base tokens per §2.1 and semantic hues to their dark column (`FL1` → `#5B9BF5`, `PROBLEM` → `#E8695B`, `FIX` → `#31A79D`, `BLANK` outline → `#A6AEB8`). Dash patterns, badge geometry, layout and the empty slots are identical.

**Annotations & callouts**

- Title: `Validating the ground truth: the controls the viability label has never been given`
- Section tag: `METHODS` · Figure ID: `G03`
- Panel letters: `A` · `B`
- Panel A heading: `The label as it stands`
- Panel A x axis: `Per-cell fluorescence (flat-field-corrected outline mean, camera counts)` · y axis: `Cell count (n cells)`
- Panel A tick values: `[PLACEHOLDER — presenter to supply]`
- Provenance line under the axis (ANNOTATION, `INK-2`): `stored fl = raw outline mean ÷ local illumination field (stored vs corrected ρ = 1.000); fl_raw preserves the uncorrected twin · 20 bins, linear axis — the app's own binning · dead = bright (by the gate's own convention)`
- Gate line label (two lines, right-aligned to the rule): `Gate threshold — user-set, [PLACEHOLDER — presenter to supply]` / `≈ 7 % of cells above it · "the gate is a judgment call" (notebook, 2026-07-03)`
- Saturation marker: `65 535 — 16-bit ceiling; the brightest cells clip`
- Anchor slot 1: `Unstained floor — autofluorescence + substrate` / `NOT MEASURED` / extent arrow midpoint: `position unknown — at ~1.2× live-vs-background contrast it may fall inside the live population`
- Anchor slot 2: `Killed-cell ceiling — heat- or ethanol-killed coverslip, imaged identically` / `NOT MEASURED` / extent arrow midpoint: `position unknown`
- Panel A bottom line (with a filled problem badge): `! Correction rescales cells ±30–50 % by position · raw vs corrected ρ = 0.44 · ~⅔ of the top-k "dead" set changes membership · not a size effect (corr with cell area = −0.09) — see F99`
- Panel B heading: `What would validate it`
- Row 1: badge `OPEN` · title `Negative control — unstained cells, identical acquisition` · `Material exists in the plate design (cols 1 / 4 unstained) but is scoped to the Raman stain-artifact baseline; an unstained well-group is not enforced (gap 21).` · `One session = one BF + one FL field of view (validate_fl_dims): the control must be a separate well.`
- Row 2: badge `OPEN` · title `Positive control — a known-dead population` · `"heat- or ethanol-killed coverslip imaged identically" (notebook, 2026-07-03).` · `Designed alternative: Live/Dead cols 3 / 6 — H₂O₂ both senesces and kills; the Phase-0 pilot reads 0 / 50 / 100 / 200 / 400 µM. Run? [PLACEHOLDER — presenter to supply]`
- Row 3: stripe word `PARTLY` · title `Separation — the distribution, once the axis has anchors` · `Today: one population with a bright tail, no bimodal shoulder.` · `The app already supports the honest gate: assign_groups takes two thresholds → negative / uncertain / positive.`
- Row 4: badge `OPEN` · title `Orthogonal comparator — a second opinion on the same cells` · struck sub-line: `Brightfield morphology (area, elongation, solidity, circularity)` with the reason `same modality — and area is already the ML morphology-only control` · `A spectrally distinct co-stain is blocked: all available stains are blue, one stain per coverslip. Which assay: [PLACEHOLDER — presenter to supply]` · mini-axes label `Dead fraction vs H₂O₂ dose (µM) — designed, no data`
- Asymmetry line (full width): `✓ GUARD  Raman: blanks measured every visit, never pooled across visits (background.py)` · `! Fluorescence: no blank, no unstained frame, no exposure/gain recorded in the session`
- Provenance, ANNOTATION `INK-2`, bottom-left above the takeaway strip: `Session 21 · well HDF7_2D_26 · 13 294 × 14 375 mosaic · 0.363 µm/px · "Live&Dead" channel · pHDF, single batch · 2 051 measured cells / 5 239 points`
- Locator caption: `S03–S08 · BENCH → REGISTER`
- Takeaway strip: `The viability label has no measured floor, no measured ceiling and no second opinion — so a model scored against it cannot be told apart from a bad label.`

**Deliberately omitted**

- The spectral-separation argument (dye ex/em vs the collected Stokes window) — **F31 owns it**, and repeating it here would let the audience hear "independent of Raman" as "validated as viability", which is the exact confusion this figure exists to break.
- The arithmetic of the readout (pixel-centre-in-polygon, `cell_mean_intensity`, the max-projection collapse, the `ValueError` dimension gate as a *mechanism*) — **F32 owns it**; only the one structural consequence (a control cannot share the session) survives here, as a sentence.
- F99's illumination-vs-focal-Z scatter, the cividis focal-Z plane, the two-illumination-model agreement chip, and its ghosted second mode — one cross-reference line replaces all of it. Two figures must not draw the same schematic hump.
- F57's spot-vs-mask geometry inset and the `Δρ = +0.311` per-point result — the noise-floor half of the label critique already has a home; here it is one clause at most.
- The Raman-side stain-artifact two-test gate (permutation-FDR detection + TOST certification, `ml-tab-design.md:153-162`) — it validates the model's *input*, not its target, and putting it here invites the audience to think the target is covered.
- The senescence arm of the plate, SA-β-gal, the dose-response biology and the SIPS window — motivation-section material.
- Headline model numbers (ρ ≈ 0.42, AUC ≈ 0.69) as figures on the canvas; the prevalence (≈7 %) is shown because it is a property of the label, not of a model.
- Any drawn "validated" distribution, any expected separation, any predicted effect size for the controls.
- Vendor names, catalogue numbers, and datasheet spectra — the repo records the reagent identity in F31 and nothing more.

**Data / assets needed**

1. **The per-cell fluorescence vector** — the `fl` column of `mosaic_cells.csv` inside the operator's session zip (`Save_Session_21_Date_7_7_26.zip`, ~1.6 GB, local-only; `data/` is not git-tracked). Bin with `bins=20`, linear, to match `explore_window.py:839`. This supplies the histogram, its axis limits and its tick values. `fl_raw` is the uncorrected twin if a raw arm is ever wanted (it is not, on this figure).
2. **The saved gate threshold and the realised prevalence** — from `fl_gates.json` in the same zip (`_state['fl']['gates'][cid]['thresholds'][0]`). The ≈7 % figure is recorded for this session; the threshold's numeric value is not, and stays a placeholder until read off the file.
3. **The exact N behind the histogram** — `[PLACEHOLDER — presenter to supply]`. Do not reuse 2 051 (measured cells) or ~6 400 (segmented components) for it; the histogram's N is however many cells carry a finite readout, and that count is not recorded anywhere in the repo.
4. **Unstained-control per-cell vector** — does not exist. If the presenter has, or can acquire, an unstained coverslip imaged in the same blue channel at the same exposure and gain, its per-cell readout fills anchor slot 1 and the figure changes from four unknowns to three. Until then the slot stays `BLANK`; that is the honest state.
5. **Killed-control per-cell vector** — does not exist. The notebook names the protocol (heat- or ethanol-killed coverslip, imaged identically); the acquisition is a bench task, not a software one.
6. **Acquisition settings** — exposure, gain, objective and filter cube for the fluorescence images are **not persisted** anywhere in the session (verified against `session_io.py` and the FL payload in `app_state.py`). Any claim of "imaged identically" needs the presenter's lab record: `[PLACEHOLDER — presenter to supply]`.
7. **Plate execution status** — whether the 24-well H₂O₂ plate (`docs/experiments/2026-06-29_pHDF_senescence_H2O2_protocol.md`) has been run, and whether its Live/Dead columns yielded dead fractions: `[PLACEHOLDER — presenter to supply]`. If it has, ledger row 4's empty dose axes become a real four-point plot and this figure gains its first orthogonal evidence.
8. **Which orthogonal per-cell assay** could be co-imaged given the one-blue-stain constraint: `[PLACEHOLDER — presenter to supply]`.
9. No screenshot of the running app is needed, and none should be used — the app's linear-only axis and its 20-bin default are reproduced offline in matplotlib so the panel is real vector data.

**Prompt for a graphics AI**

Draw a flat 16:9 slide (13.333 × 7.5 in), white `#FFFFFF`, Inter typeface, no shadows, no 3D, no gradients. Top-left 28 pt `#1F2937` title "Validating the ground truth: the controls the viability label has never been given"; right-aligned grey `#5B6572` tags "G03" and "METHODS". Two panels filled `#F5F7FA` with 1 px `#C7CDD6` borders, split 8 columns / 4 columns.

Panel A (letter "A" outside its top-left): a 20-bar histogram in blue `#2E74D9` — one unimodal mass toward the left with a long thin right tail — bottom and left axis spines only, no gridlines; x-axis "Per-cell fluorescence (flat-field-corrected outline mean, camera counts)", y-axis "Cell count (n cells)", tick values written as "[PLACEHOLDER — presenter to supply]". A thin grey vertical rule about three-quarters along, labelled "Gate threshold — user-set, [PLACEHOLDER — presenter to supply]" and "≈ 7 % of cells above it · the gate is a judgment call". A dotted grey vertical at the far right labelled "65 535 — 16-bit ceiling; the brightest cells clip". **Beneath the axis, two stacked empty dashed grey `#5B6572` rectangles spanning the full axis width**, the first labelled "Unstained floor — autofluorescence + substrate / NOT MEASURED", the second "Killed-cell ceiling — heat- or ethanol-killed coverslip, imaged identically / NOT MEASURED"; across each, a dashed double-headed grey arrow with "position unknown" at its midpoint. Along Panel A's bottom, a small filled crimson `#C0392B` "!" badge beside a grey line about ±30–50 % rescaling and ⅔ of the top-k "dead" set changing.

Panel B (letter "B"), headed "What would validate it": four rows separated by hairlines, each with a small badge at the left — three outlined crimson "!" badges reading OPEN and one grey half-tone stripe reading PARTLY. Row titles: "Negative control — unstained cells, identical acquisition"; "Positive control — a known-dead population"; "Separation — the distribution, once the axis has anchors"; "Orthogonal comparator — a second opinion on the same cells". Row 4 contains a struck-through line "Brightfield morphology (area, elongation, solidity, circularity)" crossed by a dashed crimson stroke with a ✕ and the reason "same modality — and area is already the ML morphology-only control", plus a tiny empty dashed axes box ticked 0 · 50 · 100 · 200 labelled "Dead fraction vs H₂O₂ dose (µM) — designed, no data".

Across the bottom above the takeaway: a small teal `#0F766E` "✓ GUARD" chip with "Raman: blanks measured every visit, never pooled across visits", then an outlined crimson "!" badge with "Fluorescence: no blank, no unstained frame, no exposure/gain recorded in the session". Bottom strip: a 3 px blue `#2E74D9` left rule, then the bold takeaway "The viability label has no measured floor, no measured ceiling and no second opinion — so a model scored against it cannot be told apart from a bad label." No legends, no icons, no colour ramps.

---

### G04 — Spectral quality: what the detector actually delivered, and what nothing checks

**Section:** Methods (adjacent to F36) · **Priority:** core · **Type:** four-panel quality dossier — real raw spectra with an intensity-headroom rail, a bimodal SNR histogram beside a six-row reject ledger, a calibration chain from excitation wavelength to detector channel with a residual slot, and a repeat-exposure protocol with its ±Δ acceptance band

**Why this figure exists**

This is the first question a spectroscopist asks and the deck currently cannot answer it. The external review states it as a single high-severity finding: *"No spectral QC gate. The only per-spectrum handling is despiking — no detector-saturation, SNR, or off-cell/blank rejection anywhere. Saturated/dead/off-cell spectra average into per-cell means and enter the significant-wavenumber tests indistinguishably from signal"* (`docs/planning/EXTERNAL_REVIEW_2026-07-13.md:139`, effort L, verified high). It is still unbuilt: there is **no `spectral_qc.py` anywhere under `src/raman/`** — a search for `*qc*.py` returns only `storage_qc.py`, which is the cross-visit storage-time readout, a different thing entirely. F36 already quantifies the despiker, but the despiker *repairs* and never *rejects* (`src/raman/imaging/preprocess.py:52`), so it is not a gate. Today `build_art_from_merged` drops exactly two classes of row — a cell id absent from the current segmentation (`n_unmatched`) and a user exclusion (`n_excluded`) — and neither is a statement about spectral quality (`src/raman/analysis/analysis_ingest.py:96-101`). Downstream, non-finite cells vanish from the tests with no count at all (`group_stats.py:152-155`, `correlation.py:71-72` — review finding S13).

The consequence is precise and it lands on the deck's own centre of gravity: F44–F51 present exact permutation p-values, max-statistic FWER, permutation-FDR and TOST equivalence over 668 wavenumbers, and the ML tab spec names the QC gate as an explicit **prerequisite** so that "models never train on garbage spectra" (`docs/superpowers/specs/2026-07-15-ml-tab-design.md:116`). Rigorous statistics over inputs of unknown quality is the one criticism the statistics figures cannot answer for themselves. This figure answers what *can* be answered from the real data — the pilot map's intensity headroom, its strongly bimodal signal-to-noise, and the calibration chain the instrument actually used — and draws the rest as a specified, unbuilt gate with its reject ledger empty, rather than implying a QC step that does not exist.

There is a second, quieter reason. The wavenumber axis arrives as bare numbers: the exported ASCII header has **thirteen keys** (`FileName, GraphName, SizeX, SizeY, SizeGraph, ScanUnit, ScanWidth, ScanHeight, ScanOriginX, ScanOriginY, ScanOriginZ, XAxisUnit, DataUnit`) and **not one of them records an excitation wavelength, a laser power, an exposure, or a calibration standard** (`Single Cell Area Scan 5_26_26/Raman Single Cell Area Scan Huh7.csv`, header block). Everything the deck says about band positions rests on a calibration whose provenance lives only in a sidecar notes file that no code in the repository reads.

**The one takeaway**

*Saturation is not the risk — the pilot map peaks at 9,325 CCD counts and no pixel comes near an ADC ceiling — the risk is that no check rejects a low-SNR or off-cell spectrum before it enters the 668-wavenumber tests.*

**What it must show**

Everything below is verified in the repository unless it is flagged **derived** (arithmetic recomputed read-only for this brief from repo files) or written as `[PLACEHOLDER — presenter to supply]`.

*The working condition, from the instrument itself.* All of this is in `Single Cell Area Scan 5_26_26/Raman Single Cell Area Scan Huh7 Notes.txt`, a WITec-written sidecar to the raw CSV:

- **Excitation Wavelength: 531.885 nm.** The WITec Control SIX laser selector reads `532 nm` (`Single Cell Area Scan 5_26_26/Control Panel of Single Cell Area Scan Huh7 Cells 5_26_26.JPG`) and `configs/config.yaml:24` records `laser_nm: 532`, but the number the spectrograph uses to convert wavelength to Raman shift is **531.885 nm**. Both are true; the figure must print both, because a 0.115 nm difference in the assumed excitation is a systematic wavenumber offset.
- **Spectrometer UHTS600S_VIS** — `Grating: G1: 300 g/mm BLZ 500.00 nm`, `Center Wavelength: 595.205 nm`, `Spectral Center: 2000.130 rel. 1/cm`.
- **Detector DU401_BVF**, serial 21906, `Readout Mode: Single Track (1-20)`, `Vertical Shift Speed: 16.25 µs`, `Horizontal Shift Speed: 0.033 MHz`, `Preamplifier Gain: 1.00`, `Cycle Time: 1.09667 s`, `Sensor Temperature: −59 °C`.
- **`Number Of Accumulations: 5`, `Integration Time [s]: 1.00000`** — this is the deck's "5 × 1 s", verified at the instrument for the 2026-05-25 area scan. `Objective Name: Zeiss EC Epiplan-Neofluar Dic 20x / 0.5`. `Start Date: Monday, May 25, 2026`, `Start Time: 8:59:02 PM`, `Duration: 10h 54m 60s` (quoted verbatim; the trailing `60s` is the instrument's own formatting). 82 × 82 points over 300 × 300 µm, scan origin Z 3.290 µm, topography correction Off.
- **Laser power is recorded nowhere.** Not in the notes, not in the ASCII header, not visible in the control-panel screenshot. The app's Targeting Setup carries a laser-power field, but its 15 mW is a **UI default, not a measurement** (`src/raman/targeting/targeting_window.py:422-431`). Any dose or irradiance number on this slide is therefore `[PLACEHOLDER — presenter to supply]`.
- **Correction to the source material.** The brief's "working condition (532 nm, 5 × 1 s)" is verified for the **area scan**. The targeted 5,239-point acquisition stores its own `acq_integration_s` / `acq_accumulations` / `laser_power_mw` in the session manifest (`src/raman/targeting/targeting_session.py:259-262`), and the app's defaults are **1.0 s × 1 accumulation** (`targeting_window.py:440-453`) — *different* from the area scan. The presenter must read the real values off `Save_Session_23_Date_7_20_26.zip` before this figure claims 5 × 1 s for the targeted dataset.

*Panel A — the raw spectra, and the headroom above them.* Source `data/interim/huh7_singlecell_5_26_26/spectra.npz` (`spectra` (6724, 1024) float32 in CCD counts, `wavenumbers` (1024,) float64, `xy`).

- **Derived, recomputed read-only for this brief:** global minimum **685.8** counts, global maximum **9,325.0** counts. Per-pixel maximum across the 6,724 pixels: min **1,333.8** · 1st pct **1,607.3** · median **3,665.4** · 99th pct **7,662.4** · max **9,325.0**.
- **Derived:** the number of pixels with any channel at or above 16,383 / 32,767 / 60,000 / 65,535 counts is **zero in every case**. Exactly one channel in the whole cube sits at the global maximum, in one pixel — a single value, not a clipped plateau.
- Therefore, **on this map, saturation is not the failure mode**: if the ADC is 16-bit the peak sits at **14.2 %** of full scale (derived). **The detector bit depth is not recorded in any repo artifact**, so the ceiling itself is `[PLACEHOLDER — presenter to supply] (counts)` and the 14.2 % must be printed as conditional on it. This is the honest form of the claim and it is stronger than it looks: a saturation check cannot be threshold-set from data the repository holds.
- Three representative pixels must be drawn from the real cube: a high-signal on-cell pixel, a median pixel, and an off-cell substrate pixel. The presenter supplies the three pixel ids and the y-tick values; the traces themselves are rendered from the npz.

*Panel B — signal-to-noise, and the ledger that does not exist yet.*

- **The project has not defined an SNR estimator.** That is the point of the panel, and the figure must say so. Task 0.7 requires thresholds "set from a small hand-adjudicated set of real spectra", audited and versioned per run, not guessed (`docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md:246-248`).
- **A provisional estimator, computed read-only for this brief, stated in full so it is reproducible and falsifiable:** noise σ = 1.4826 × MAD(Δy)/√2 over the 233 channels of the signal-free 1800–2700 cm⁻¹ window; signal = the maximum height of the CH-stretch band above a straight local baseline drawn between 2750 and 3050 cm⁻¹; SNR = signal/σ. **This is not the project's estimator — the project has none.** Label it in-panel as provisional.
- **Derived under that estimator, on the 6,724-pixel map:** σ median **3.15** counts (p1 2.31, p25 2.83, p75 3.98, p99 7.34). CH-stretch height median **11.4** counts (p25 7.6, p75 123.7, p99 736.6, max 1181.2). SNR p5 **1.5** · p25 **2.6** · median **3.9** · p75 **30.2** · p95 **89.1** · max **234.7**. Fraction of pixels below SNR 5 = **58.2 %** (3,911 of 6,724); below SNR 10 = **65.5 %** (4,402); below SNR 2 = **12.2 %** (817).
- **The distribution is strongly bimodal, and the bimodality is the off-cell axis made visible** — a raster over sparse cells in a 300 × 300 µm field spends most of its pixels on substrate. That is exactly the population the "off-cell" third of the gate is meant to catch. **It is not the yield for the targeted acquisition**, where points are placed on cells by design; that histogram is `[PLACEHOLDER — presenter to supply]` until the gate runs on the real session.
- **The reject ledger, six rows, two of them real.** Denominators verified: **2,044 cells, 5,239 measured points** on the real session (`RESEARCH_NOTEBOOK.md:4176`; the nuclear/cytoplasm split 400 + 4,839 = 5,239 at `:1265` is consistent). Rows and status:
  - `cell id absent from segmentation` — **BUILT**, counted as `n_unmatched`, and for a committed well it now *raises* rather than dropping silently (`analysis_ingest.py:96-113`). Count: `[PLACEHOLDER — presenter to supply] (n cells)`.
  - `user exclusion` — **BUILT**, counted as `n_excluded`, audited row-by-row in `exclusions_log.csv` with columns `timestamp, cell_id, x_px, y_px, area_px, action, excl_reason, was_measured, user` (`src/raman/core/exclusion_log.py:9`). Count: `[PLACEHOLDER — presenter to supply] (n cells)`.
  - `detector saturation / clipping` — **SPECIFIED, NOT BUILT.** Count: `[PLACEHOLDER — presenter to supply] (n points)`.
  - `low SNR` — **SPECIFIED, NOT BUILT.** Count: `[PLACEHOLDER — presenter to supply] (n points)`.
  - `off-cell / low single-cell purity` — **SPECIFIED, NOT BUILT.** The primitive already exists: purity reuses the laser-spot footprint, `footprint ∩ cell / footprint` (`docs/superpowers/specs/2026-07-14-per-point-fl-colocalization-design.md:380-386`). Count: `[PLACEHOLDER — presenter to supply] (n points)`.
  - `non-finite` — **DROPPED SILENTLY TODAY**, with no count, no ids, no audit entry (S13; `group_stats.py:152-155`). Count: unknown by construction.
- **The noise reference the gate needs is already in the data.** The acquisition places blank targets alongside the cells and the app derives a per-round mean blank spectrum, refusing to pool blanks across visits (`src/raman/imaging/background.py`, `mean_blank_spectrum` / `backgrounds_by_round`). An SNR estimator built on the measured blanks rather than on a chosen silent window is available for free — the panel should say so in one line, because it is the cheapest honest route to the missing number.

*Panel C — the wavenumber calibration chain, and the residual nobody has measured.*

- **The chain, all three links verified:** excitation **531.885 nm** → grating **300 g/mm, blaze 500 nm**, centre **595.205 nm** → axis spectral centre **2000.130 rel. cm⁻¹**.
- **Internal consistency check, derived:** 10⁷/531.885 − 10⁷/595.205 = **2000.122 cm⁻¹**, against the instrument's printed **2000.130 cm⁻¹** — agreement to **0.008 cm⁻¹**. And the delivered axis is centred exactly there: channel 512 (0-based) sits at **2000.1018 cm⁻¹** (`data/interim/huh7_singlecell_5_26_26/spectra.npz`). The axis is therefore *internally* consistent with the stated grating setting. **This is not a calibration.** It proves the arithmetic, not the wavelength.
- **An external calibration against a standard does not exist in this repository.** No silicon, no neon, no polystyrene, no acetaminophen measurement, no residual table — a full-text search for `520.7`, `silicon`, `neon lamp`, `polystyrene`, `acetaminophen` over `src/`, `docs/`, `configs/` returns nothing. Every calibration residual on this slide is `[PLACEHOLDER — presenter to supply] (cm⁻¹)`.
- **Where silicon would land, derived:** 520.7 cm⁻¹ maps to absolute wavelength **547.035 nm** at 531.885 nm excitation, falls on **channel 171** whose axis value is **520.8194 cm⁻¹** (**+0.119 cm⁻¹** from nominal), and sits **inside** the kept crop window [373.2310, 3097.4024] cm⁻¹ (F36). The local channel pitch there is **4.7202 cm⁻¹**.
- **The channel pitch is the floor on any residual claim, and it is coarse.** With a 300 g/mm grating the axis steps **5.2094 cm⁻¹** at the first channel and **3.1458** at the last (`ingest_log.yaml`; median 3.9884). Near silicon one channel is 4.72 cm⁻¹ wide, so naive peak-picking cannot resolve better than about **±2.4 cm⁻¹** — sub-channel accuracy requires fitting, and the fit must be stated. **Derived, and this is the sentence that makes the panel matter:** the deck's own cited band centres do not sit on channels. Nearest-channel offsets are **1004 → channel 276 at 1003.2803 (−0.720 cm⁻¹)** · **1440 → channel 376 at 1439.6747 (−0.325)** · **1660 → channel 428 at 1658.3080 (−1.692)** · **2900 → channel 751 at 2900.7277 (+0.728)**. A ±2 cm⁻¹ calibration error is invisible against that grid and is exactly the size that reassigns a band.
- **The residual sub-plot is drawn empty**, axes and acceptance criterion only — measured wavenumber minus certified wavenumber against Raman shift, with the presenter's tolerance band and the placeholder string in the plot area. Do not draw a schematic residual scatter; an invented residual is worse than an empty axis.

*Panel D — the repeat-exposure check that bounds photodamage.*

- **No repeat-measurement or photodamage experiment exists in the repository.** Photobleaching appears only as a *design rationale for avoiding* per-cell autofocus (`docs/superpowers/specs/2026-07-04-focal-z-banding-design.md:56`; `…witec-com-acquisition-driver-design.md:20,46`). Every stability number on this panel is `[PLACEHOLDER — presenter to supply]`.
- **The exposure budget, verified and derived.** Per spot: 5 accumulations × 1.00000 s integration = **5.00 s of integration**; at the detector's **1.09667 s cycle time** that is **5.4834 s of detector cycles per spot** (derived). Across the map, 39,300 s of stated duration over 6,724 pixels = **5.845 s per pixel**, so detector cycles account for **93.8 %** of the wall clock (derived) — the stage barely rests between spots. Whether the sample is illuminated *between* accumulations is not recorded: `[PLACEHOLDER — presenter to supply]`.
- **The footprint the dose lands on, derived from repo constants.** Spot Ø = 1.22 · λ / NA (`src/raman/targeting/targeting_window.py:2049`). At 531.885 nm with the area scan's 20× / NA 0.50 that is **Ø 1.30 µm**, area **1.32 µm²** — this is the deck's canonical 1.3 µm laser-spot motif, and it belongs to the 20× objective. The targeting UI's 50× (Zeiss LD EC Epiplan-Neofluar, NA 0.55) gives **Ø 1.18 µm** (derived; the notebook records the matching 1.6 px spot radius at 0.363 µm pixels, and flags that **NA is not persisted in the session** — `RESEARCH_NOTEBOOK.md:4191-4193`). Irradiance = power / 1.32 µm², and power is `[PLACEHOLDER — presenter to supply] (mW)`, so no irradiance may be printed.
- **The protocol to draw:** N consecutive acquisitions at the working condition on one spot on one cell, no stage motion between them, repeated over `[PLACEHOLDER — presenter to supply]` cells; readout = change in a small number of named band intensities versus repeat number, expressed as a percentage of repeat 1. **The acceptance criterion is an equivalence test, not a null test** — the deck already owns that machinery (F46, F47): repeats must fall inside ±Δ, with Δ stated in advance. Draw the ±Δ band; leave the data out.

**Layout**

Canvas 13.333 × 7.5 in, margins per §5 (left/right 0.55, top 0.45, bottom 0.40). Title band top-left: "Spectral quality: what the detector actually delivered, and what nothing checks". `G04` in ANNOTATION mono top-right, section tag `METHODS` right-aligned on the title baseline. Body y = 1.30–6.55 in. **6 + 6 column split, two rows.** Reading order strictly A → B → C → D.

Panel columns: **A and C at x 0.55–6.52 in (5.97 in wide); B and D at x 6.82–12.78 in (5.96 in wide)**, horizontal gutter 0.30 in. **Row 1 y 1.30–3.80 in; row 2 y 4.06–5.93 in**, vertical gutter 0.26 in. Every panel is `PANEL` fill with a 1 px `RULE` border and 0.18 in inner padding. Panel letters `A`–`D` at HEAD size, top-left, outside the box, offset 0.10 in left and 0.02 in up.

Row 2 is deliberately shorter than row 1: the measured content lives in A and B, and the two unbuilt panels should not out-weigh it.

**Panel A — "What one raw spectrum looks like" · y 1.30–3.80 in.**

- **A1 · SPECTRA, plot area 5.15 × 1.62 in, y 1.62–3.24.** x = `Raman shift (cm⁻¹)`, full native span, ticks at `−326 · 1000 · 2000 · 3000 · 3810`. y = `Intensity (CCD counts)`, ticks `0 · 2000 · 4000 · 6000 · 8000 · 9325`. Three real traces, all `RAMAN-532`: on-cell (2 px solid), median pixel (1.5 px solid), off-cell substrate (1.5 px dashed `4,3`). No fill under any curve, no gridlines. Four short `INK-2` tick marks along the top of the plot area at 1004 · 1440 · 1660 · 2900 cm⁻¹ with the band names in ANNOTATION — the same four the deck cites elsewhere.
- **A2 · HEADROOM RAIL, 5.15 × 0.34 in, y 3.34–3.68.** A single horizontal rail on a linear counts axis from 0 to the ADC ceiling. A solid `RAMAN-532` block from 0 to 9,325 labelled `observed max 9,325`; the remainder left as empty `PANEL` fill with a 1 px `RULE` outline; a dashed `INK-2` end cap at the ceiling labelled `ADC ceiling [PLACEHOLDER — presenter to supply] (counts)`. Four small `INK` caret marks beneath the rail at 1,334 / 3,665 / 7,662 / 9,325 with the ANNOTATION caption `per-pixel maximum: min · median · p99 · max (n = 6,724 pixels)`. One ANNOTATION line beneath: `0 pixels reach 16,383 · 32,767 · 60,000 · 65,535 counts — derived`.

**Panel B — "Signal-to-noise, and the six ways a spectrum could be rejected" · y 1.30–3.80 in.**

- **B1 · SNR HISTOGRAM, plot area 3.05 × 1.55 in, left-aligned inside the panel, y 1.62–3.17.** x = `SNR (unitless, provisional estimator)` on a log scale, ticks `1 · 3 · 10 · 30 · 100 · 235`. y = `Count (n pixels)`. Bars `NEUTRAL-2` with a 1 px `NEUTRAL-4` outline; the distribution is visibly two-humped. A vertical 1.5 px dashed `INK-2` line at the median 3.9 labelled `median 3.9`. A vertical 1.5 px dashed `PROBLEM` line with an OPEN badge at an unset position labelled `SNR threshold — not set`. Direct labels on the two humps: `off-cell substrate` (left) and `on-cell` (right). One ANNOTATION line beneath the axis: `58.2 % of pixels below SNR 5 (3,911 / 6,724) — derived, area-scan map, NOT the targeted point set`.
- **B2 · ESTIMATOR BOX, 3.05 × 0.42 in, y 3.24–3.66**, `PAPER` fill, 1 px `RULE` border, two ANNOTATION lines giving the formula (see Annotations). This is what makes B1 falsifiable.
- **B3 · REJECT LEDGER, 2.45 × 2.04 in, right-aligned inside the panel, y 1.62–3.66.** Six rows, each: a 0.16 in status square, the reason in LABEL, the count in LABEL weight 500 right-aligned, and a 4 px `BUILD-STATUS` stripe along the row's bottom edge (§6.11) — solid `SOFTWARE` for the two built rows, vertical-hatched `NEUTRAL-3` for the three specified-not-built rows, and for the non-finite row a solid `PROBLEM` stripe (it is not "not built", it is silently wrong today). Header row `Reason · n`. The status word (`BUILT` / `NOT BUILT` / `SILENT`) in ANNOTATION caps at each row's right edge. One `PROBLEM` badge (§6.8) at the block's top-left reading `no spectral QC gate`.

**Panel C — "The calibration chain — and the residual nobody has measured" · y 4.06–5.93 in.**

- **C1 · CHAIN, 5.61 × 0.52 in, y 4.34–4.86.** Three boxes joined by two 2 px `INK-2` dataflow arrows with open 30° V-heads: `531.885 nm excitation` → `300 g/mm · centre 595.205 nm` → `axis centre 2000.130 cm⁻¹`. Each box `PANEL` fill, 1 px `RULE` border, 4 px `INSTRUMENT` left accent bar, contents in ANNOTATION mono. A single ANNOTATION line beneath the chain: `10⁷/531.885 − 10⁷/595.205 = 2000.122 cm⁻¹ · agrees to 0.008 cm⁻¹ · internal arithmetic, NOT a calibration`.
- **C2 · CHANNEL GRID, 5.61 × 0.44 in, y 4.98–5.42.** A short stretch of the real axis around 520.7 cm⁻¹ drawn as evenly spaced 1 px `RULE` verticals at the true channel positions (pitch 4.7202 cm⁻¹ there), with channel 171 labelled `520.8194` in ANNOTATION mono. A single filled `INK` diamond at nominal 520.7 with the leader `Si standard 520.7 cm⁻¹ → +0.119 from the nearest channel`. A dimension line between two adjacent verticals labelled `one channel = 4.72 cm⁻¹`.
- **C3 · RESIDUAL SLOT, 2.60 × 0.72 in, y 5.50–5.93, right-aligned in the panel.** Empty plot: x = `Raman shift (cm⁻¹)`, y = `Measured − certified (cm⁻¹)`, symmetric limits about a labelled zero line. A horizontal `EQUIV`-tint band about zero at ±`[PLACEHOLDER — presenter to supply]`, and the string `[PLACEHOLDER — presenter to supply]` centred in the plot area in ANNOTATION `INK-2`. **No markers.** To its left, y 5.50–5.93, a 2.85 in wide ANNOTATION block listing the four nearest-channel offsets (see Annotations).

**Panel D — "Repeat exposure at the working condition" · y 4.06–5.93 in.**

- **D1 · EXPOSURE TIMELINE, 5.61 × 0.46 in, y 4.34–4.80.** Five touching `RAMAN-532` blocks of equal width labelled once beneath as `5 × 1.00 s integration`, each separated by a 0.097 s `NEUTRAL-1` readout sliver; a dimension line spanning all five labelled `5.4834 s of detector cycles per spot (1.09667 s cycle time) — derived`. Beneath, one ANNOTATION line: `93.8 % of the 5.845 s per-pixel wall clock — derived`.
- **D2 · DOSE EQUATION, 2.60 × 0.50 in, y 4.92–5.42, left-aligned.** Three ANNOTATION lines in the form `quantity = value (unit)`, the last one a placeholder (see Annotations). `PAPER` fill, 1 px `RULE` border.
- **D3 · STABILITY SLOT, 2.85 × 1.01 in, y 4.92–5.93, right-aligned.** Empty plot: x = `Repeat number (unitless)`, ticks `1 · 2 · 3 · 4 · 5`; y = `Band intensity change (%)`, zero line labelled. A horizontal `EQUIV`-tint band about zero at ±`[PLACEHOLDER — presenter to supply] %` with the direct label `acceptance band (TOST, Δ pre-registered)`. `[PLACEHOLDER — presenter to supply]` centred in the plot area. **No curve, no markers, no schematic trend.**
- Panel D carries a 4 px vertical-hatched `NEUTRAL-3` BUILD-STATUS stripe along its full bottom edge with `SPECIFIED, NOT BUILT` in ANNOTATION caps at bottom-right. Panel C carries the same stripe **only under C3**, since C1 and C2 are measured.

**Provenance strip and locator.** A single ANNOTATION line at y 6.10 in, x 0.55–10.08, `INK-2` (see Annotations). **Locator inset** 2.60 × 0.52 in, right edge on the right margin, x 10.18–12.78, y 6.03–6.55: 18-segment rail, active run filled `SOFTWARE` `#46618C` with a 1 px `INK` outline, caption `S13–S17 · ACQUIRE–RE-JOIN`. *(Designer: confirm the exact stage indices against the canonical S1–S18 rail in F19 before export; until confirmed, print `[PLACEHOLDER — presenter to supply] · ACQUIRE–RE-JOIN`.)*

**Takeaway strip** from y 6.65 in, height 0.45 in, 3 px `PROBLEM` `#C0392B` left rule.

Approximate canvas share: Panel A ≈ 24 %, Panel B ≈ 24 %, Panel C ≈ 17 %, Panel D ≈ 17 %, title + takeaway + locator + provenance ≈ 18 %.

**Color & style application**

- **`RAMAN-532` `#17A81A`** — all three spectra in A1, the headroom block in A2, and the five integration blocks in D1. All three A1 traces are green because **all three are real Raman spectra**; per motif §6.1 the *state* of the off-cell trace is carried by an overlay, not by recolouring it — a small `EXCLUDED` chip (grey 45° hatch + `✕`) sits immediately left of its direct label `off-cell (substrate)`. Line style plus that chip plus the label give three redundant encodings, so the green is never doing the work alone.
- **`EXCLUDED` `#98A1AC` + 45° hatch + `✕`** — the off-cell chip in A1 only. It must not be used for the ledger rows in B3; those carry BUILD-STATUS stripes, because "this check does not exist" is a build state, not a rejection.
- **`PROBLEM` `#C0392B`** — strictly three uses, all badge-or-rule, never a data mark: the `no spectral QC gate` badge on B3; the unset-threshold rule in B1 (dashed, with an OPEN badge — §6.9, `PANEL` fill with a 1.5 px `PROBLEM` outline, because this is an open item, not a fixed one); and the solid `PROBLEM` BUILD-STATUS stripe on the non-finite ledger row. This satisfies §3: crimson and green co-occur, but crimson is only ever a badge or a rule and never a same-shape sibling of a green object.
- **`FIX` `#0F766E` does not appear.** The gate is not built; giving it a `FIX` chip or a `✓` would assert a guard that does not exist. This is deliberate and must be preserved through revisions.
- **`INSTRUMENT` `#3A3F45`** — 4 px left accent bars on the three C1 chain boxes only. Correct register: those are hardware facts. Never a data mark, never on an axis.
- **`EQUIV` `#E1D8EC` (SIG at 22 % tint)** — the ±Δ acceptance bands in C3 and D3, each drawn with its ±Δ explicitly labelled as §2.3 requires. These are acceptance *criteria*, not results; no `SIG` fill and no verdict marker appears anywhere in this figure.
- **`NEUTRAL-2` `#BFC6CF` bars with `NEUTRAL-4` `#6B7480` outlines** — the SNR histogram. The two humps are non-semantic categories, so they get value + direct labels, not hues.
- **`SOFTWARE` `#46618C`** — solid BUILD-STATUS stripes on the two built ledger rows, and the active locator segments. **`NEUTRAL-3` `#98A1AC` vertical hatch** — the SPECIFIED-NOT-BUILT stripes (§6.11 fixes vertical hatch as planned/not-built; do not substitute another angle).
- **`INK` `#1F2937`** — type, axis lines, dimension lines, the Si diamond. **`INK-2` `#5B6572`** — all ANNOTATION, units, the dataflow arrows in C1, the median rule in B1, the band tick marks in A1, and every `[PLACEHOLDER — presenter to supply]` string (the design system fixes placeholders as ANNOTATION type in `INK-2`).
- **`PANEL` `#F5F7FA`** with 1 px **`RULE` `#C7CDD6`** for all four panels; **`PAPER` `#FFFFFF`** for the B2 estimator box, the B3 ledger, and D2, so they read as insets rather than as panels.
- **Motifs reused:** problem badge §6.8, OPEN badge §6.9, dataflow arrow §6.7, architecture BUILD-STATUS stripe §6.11 (applied to ledger rows and panel edges — closest rule wins), locator inset §5. **No gate diamond**: §6.10's geometry implies a live decision, and drawing one for an unbuilt check would over-claim. No cell glyph, no nucleus, no swimlane, no coverslip.
- **Grayscale:** the only same-shape fills that share a panel are the histogram bars (one fill) and the ledger stripes (`SOFTWARE` L*≈40 vs `NEUTRAL-3` L*≈65 vs `PROBLEM` L*≈46 — the two dark ones are separated by hatch, not by value, which is the required redundant encoding).
- **Dark variant:** `#12161B` / `#1B2129` / `#39414B` / `#EDEFF2` / `#A6AEB8`; green `#3FD13F`, crimson `#E8695B`, instrument `#8B949E`, software `#7C9BC9`, EQUIV `#3A2B4D`. Hatch angles, dash patterns, marker shapes and layout identical.

**Annotations & callouts**

- Title: `Spectral quality: what the detector actually delivered, and what nothing checks` · section tag `METHODS` · id `G04`.
- Panel A heading: `A · What one raw spectrum looks like`; sub-line in ANNOTATION: `Huh7 area scan, 2026-05-25 · 532 nm nominal (531.885 nm used in the axis calculation) · 5 × 1.00 s · 20× / NA 0.50 · 82 × 82 over 300 × 300 µm`.
- A1 axis titles: `Raman shift (cm⁻¹)` · `Intensity (CCD counts)`. Direct trace labels: `on-cell` · `median pixel` · `✕ off-cell (substrate)`. Band ticks: `1004 Phe` · `1440 lipid CH₂` · `1660 amide I` · `2900 CH stretch`.
- A2 labels: `observed max 9,325` · `ADC ceiling [PLACEHOLDER — presenter to supply] (counts)` · `per-pixel maximum: min 1,334 · median 3,665 · p99 7,662 · max 9,325 (n = 6,724 pixels)` · `0 pixels reach 16,383 · 32,767 · 60,000 · 65,535 counts — derived`.
- Panel B heading: `B · Signal-to-noise, and the six ways a spectrum could be rejected`.
- B1 axis titles: `SNR (unitless, provisional estimator)` · `Count (n pixels)`. In-plot: `median 3.9` · `SNR threshold — not set` · `off-cell substrate` · `on-cell`. Footnote: `58.2 % of pixels below SNR 5 (3,911 / 6,724) — derived, area-scan map, NOT the targeted point set`.
- B2 box, two lines: `Provisional, stated so it can be checked: σ = 1.4826 · MAD(Δy)/√2 over 1800–2700 cm⁻¹ (233 channels); signal = CH-stretch height above a 2750→3050 cm⁻¹ local baseline.` / `The project has NOT adopted an SNR estimator — Task 0.7 requires thresholds set from hand-adjudicated spectra, audited and versioned per run.`
- B3 header: `Reason · n` · badge `no spectral QC gate`. Rows, in order: `cell id absent from segmentation · [PLACEHOLDER — presenter to supply] · BUILT` · `user exclusion (audited) · [PLACEHOLDER — presenter to supply] · BUILT` · `detector saturation / clipping · [PLACEHOLDER — presenter to supply] · NOT BUILT` · `low SNR · [PLACEHOLDER — presenter to supply] · NOT BUILT` · `off-cell / low purity · [PLACEHOLDER — presenter to supply] · NOT BUILT` · `non-finite · uncounted · SILENT`. Footer, ANNOTATION: `Denominator: 2,044 cells · 5,239 measured points. The despiker repairs, it never rejects — F36.` Second footer: `The blanks already collected each round are the noise reference an SNR check needs (background.py).`
- Panel C heading: `C · The calibration chain — and the residual nobody has measured`.
- C1 boxes: `531.885 nm excitation` · `300 g/mm · BLZ 500 nm · centre 595.205 nm` · `axis centre 2000.130 cm⁻¹ (channel 512 = 2000.1018)`. Beneath: `10⁷/531.885 − 10⁷/595.205 = 2000.122 cm⁻¹ · agrees to 0.008 cm⁻¹ · internal arithmetic, NOT a calibration`.
- C2 labels: `Si standard 520.7 cm⁻¹ → nearest channel 171 at 520.8194 (+0.119 cm⁻¹)` · `one channel = 4.72 cm⁻¹` · `axis pitch 5.21 → 3.15 cm⁻¹ across the detector`.
- C3 left block, four ANNOTATION lines: `Nearest-channel offset for the bands this deck cites — derived:` / `1004 → 1003.2803 (−0.720)  ·  1440 → 1439.6747 (−0.325)` / `1660 → 1658.3080 (−1.692)  ·  2900 → 2900.7277 (+0.728)` / `A ±2 cm⁻¹ calibration error is invisible against this grid — and is the size that reassigns a band.`
- C3 plot: axis titles `Raman shift (cm⁻¹)` · `Measured − certified (cm⁻¹)`; band label `± [PLACEHOLDER — presenter to supply] (cm⁻¹)`; centred string `[PLACEHOLDER — presenter to supply]`. Caption beneath: `No standard has been measured in this project — no silicon, neon, polystyrene or acetaminophen record exists anywhere in the repository.`
- Panel D heading: `D · Repeat exposure at the working condition`.
- D1 labels: `5 × 1.00 s integration` · `5.4834 s of detector cycles per spot (1.09667 s cycle time) — derived` · `93.8 % of the 5.845 s per-pixel wall clock — derived`.
- D2, three lines: `Spot Ø = 1.22 · λ / NA = 1.30 µm at 531.885 nm, NA 0.50 (area scan) — derived` / `Illuminated area = 1.32 µm² — derived` / `Laser power = [PLACEHOLDER — presenter to supply] (mW) → no dose or irradiance may be printed.`
- D3: axis titles `Repeat number (unitless)` · `Band intensity change (%)`; band label `acceptance band (TOST, Δ pre-registered): ± [PLACEHOLDER — presenter to supply] %`; centred string `[PLACEHOLDER — presenter to supply]`. Caption: `Protocol: N consecutive acquisitions on one spot, no stage motion, repeated across [PLACEHOLDER — presenter to supply] cells. Equivalence, not a null test.`
- Panel status words: `SPECIFIED, NOT BUILT` at the bottom-right of panel D and under C3.
- Provenance strip (y 6.10, ANNOTATION, `INK-2`): `Measured values from data/interim/huh7_singlecell_5_26_26/spectra.npz + the WITec sidecar notes · counts marked "derived" recomputed read-only · everything else is a placeholder because the gate does not exist yet.`
- Locator caption: `S13–S17 · ACQUIRE–RE-JOIN`.
- Takeaway strip: `Saturation is not the risk — the pilot peaks at 9,325 counts, nowhere near any ceiling — the risk is that nothing rejects a low-SNR or off-cell spectrum before it enters the tests.`

**Deliberately omitted**

- **The despiker.** F36 owns it entirely — its threshold, its ±4 replacement window, its 1,489 replaced columns. This figure states in one footnote only that it repairs and never rejects, which is the one fact G04 needs from it.
- **The crop and the 1024 → 668 arithmetic.** Also F36's. C2 borrows only the local channel pitch, because the pitch is what bounds a calibration residual.
- **The arPLS baseline, Savitzky–Golay and L2 normalisation.** They act after the point at issue; a QC gate belongs at ingest, before any of them.
- **A schematic residual scatter and a schematic photobleaching decay curve.** Both would be the most persuasive objects on the slide and both would be invented. The empty axis plus a labelled acceptance band is the honest form, and §1.8 forbids passing an unmeasured curve off as data.
- **The proposed gate drawn as a live gate diamond.** §6.10's geometry reads as a decision that happens; nothing here happens yet.
- **Flat-field, background subtraction and the FL gate readout.** F33 owns the two backgrounds and their arithmetic; the FL-gate correction (review finding S7) is a separate defect on a separate figure.
- **The full external-review table.** One badge and one row-status column carry the finding; the review's other fourteen items belong to the Problems section.
- **Detector make/model minutiae** — shift speeds, preamp gain, sensor temperature, serial number. Real and citable, but speaker-notes material; only the cycle time is load-bearing here because it sets the dose arithmetic.
- **Any absolute intensity comparison across coverslips.** Not supported by the data and not this figure's claim.

**Data / assets needed**

Panels A and B must be rendered from real data; C1, C2 and D1 are drawable from constants already verified below; C3 and D3 are empty by design.

1. **`data/interim/huh7_singlecell_5_26_26/spectra.npz`** — keys `spectra` (6724, 1024) float32 CCD counts, `wavenumbers` (1024,) float64, `xy`. **Local-only, under `data/`; the repo tracks code, not data.** Panel A's three traces and panel B's histogram both come from this file.
2. **Recipe for A1:** pick three pixels — one in the top decile of CH-stretch height, one at the median, one clearly on substrate — and export the full 1024-channel raw trace for each. *Presenter supplies:* the three pixel ids and, if the on-cell trace is clipped for legibility, the clip value.
3. **Recipe for B1:** compute σ = 1.4826 · MAD(diff(y))/√2 over the 1800–2700 cm⁻¹ window (233 channels on this axis) and the CH-stretch height above a linear 2750→3050 cm⁻¹ baseline, per pixel; histogram the ratio on a log x axis. The percentile values in "What it must show" were produced exactly this way and can be used to set the axis limits and verify the render. **This estimator is provisional and must be labelled as such on the slide.**
4. **`Single Cell Area Scan 5_26_26/Raman Single Cell Area Scan Huh7 Notes.txt`** — every instrument constant in panels C and D (excitation 531.885 nm, grating, centre wavelength, spectral centre, detector, cycle time, accumulations, integration, objective, duration). **Local-only.** `Single Cell Area Scan 5_26_26/Control Panel of Single Cell Area Scan Huh7 Cells 5_26_26.JPG` corroborates the `532 nm` UI label, `Integration Time [s] 1`, `Accumulations 5` and the spectrograph string — useful for verification, **not** to be pasted into the figure.
5. **Repo text, all verifiable:** `docs/planning/EXTERNAL_REVIEW_2026-07-13.md:139,178`; `docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md:145-147,246-248`; `docs/superpowers/specs/2026-07-15-ml-tab-design.md:116,288`; `docs/superpowers/specs/2026-07-14-per-point-fl-colocalization-design.md:380-386`; `src/raman/analysis/analysis_ingest.py:96-113`; `src/raman/imaging/preprocess.py:52`; `src/raman/imaging/background.py`; `src/raman/core/exclusion_log.py:9`; `src/raman/analysis/group_stats.py:152-155`; `src/raman/targeting/targeting_session.py:259-262`; `src/raman/targeting/targeting_window.py:416-455,2049`; `configs/config.yaml:24,60`; `data/interim/huh7_singlecell_5_26_26/ingest_log.yaml`; `RESEARCH_NOTEBOOK.md:1265,4176,4191-4193`.
6. **The presenter must supply, and the figure prints `[PLACEHOLDER — presenter to supply]` until they do:** the detector ADC ceiling in counts; the laser power at the sample in mW; the targeted session's real integration time and accumulation count (read from `data/targeting/sessions/Save_Session_23_Date_7_20_26.zip`); `n_unmatched` and `n_excluded` for that session; a wavenumber-calibration measurement against a certified standard with its residuals and tolerance; the repeat-exposure series with its pre-registered ±Δ; and the number of cells the repeat series covers.
7. **Confirm before export:** the locator stage indices against F19's canonical S1–S18 rail.

**Prompt for a graphics AI**

Draw a flat vector 13.333 × 7.5 in slide, white `#FFFFFF`, Inter type, no shadows, no 3D, no icons, no gradients. Title top-left at 28 pt: "Spectral quality: what the detector actually delivered, and what nothing checks"; `G04` and `METHODS` top-right in grey `#5B6572`. Four equal panels in a 2 × 2 grid, each `#F5F7FA` with a 1 px `#C7CDD6` border, letters A–D outside their top-left corners.

**A (top-left), "What one raw spectrum looks like":** a line chart, x "Raman shift (cm⁻¹)" from −326 to 3810, y "Intensity (CCD counts)" 0 to 9325, with three green `#17A81A` traces — a bold solid "on-cell", a thin solid "median pixel", and a thin dashed "✕ off-cell (substrate)" — plus four small grey tick marks along the top labelled 1004 Phe, 1440 lipid CH₂, 1660 amide I, 2900 CH stretch. Beneath it a horizontal headroom rail: a solid green block labelled "observed max 9,325" filling only the left portion of an outlined empty bar whose right end is a dashed cap labelled "ADC ceiling [PLACEHOLDER — presenter to supply] (counts)".

**B (top-right), "Signal-to-noise, and the six ways a spectrum could be rejected":** a two-humped grey histogram, x "SNR (unitless, provisional estimator)" on a log scale 1–235, y "Count (n pixels)", with a dashed grey line at "median 3.9", a dashed red `#C0392B` line labelled "SNR threshold — not set", and the humps labelled "off-cell substrate" and "on-cell"; to its right a six-row white ledger headed "Reason · n" with a small red badge reading "no spectral QC gate", rows "cell id absent from segmentation", "user exclusion (audited)", "detector saturation / clipping", "low SNR", "off-cell / low purity", "non-finite", each ending in "[PLACEHOLDER — presenter to supply]" and a status word BUILT / NOT BUILT / SILENT, with a 4 px stripe under each row — solid blue `#46618C` for BUILT, vertical-hatched grey for NOT BUILT, solid red for SILENT.

**C (bottom-left), "The calibration chain — and the residual nobody has measured":** three small boxes with dark-grey left accent bars joined by thin arrows — "531.885 nm excitation" → "300 g/mm · BLZ 500 nm · centre 595.205 nm" → "axis centre 2000.130 cm⁻¹" — beneath them a row of evenly spaced vertical channel ticks with one diamond marker labelled "Si standard 520.7 cm⁻¹ → nearest channel 171 at 520.8194 (+0.119 cm⁻¹)" and a dimension line "one channel = 4.72 cm⁻¹"; bottom-right an empty residual plot, x "Raman shift (cm⁻¹)", y "Measured − certified (cm⁻¹)", a pale purple `#E1D8EC` band about zero, and "[PLACEHOLDER — presenter to supply]" centred in the empty plot area.

**D (bottom-right), "Repeat exposure at the working condition":** five touching green blocks labelled "5 × 1.00 s integration" with a dimension line "5.4834 s of detector cycles per spot"; a small white box reading "Spot Ø = 1.22 · λ / NA = 1.30 µm", "Illuminated area = 1.32 µm²", "Laser power = [PLACEHOLDER — presenter to supply] (mW)"; and an empty plot, x "Repeat number (unitless)" 1–5, y "Band intensity change (%)", with a pale purple band about zero labelled "acceptance band (TOST, Δ pre-registered)" and "[PLACEHOLDER — presenter to supply]" centred in it. A 4 px vertical-hatched grey stripe runs along panel D's bottom edge with "SPECIFIED, NOT BUILT" at its right.

Bottom takeaway bar with a 3 px red `#C0392B` left rule: "Saturation is not the risk — the pilot peaks at 9,325 counts, nowhere near any ceiling — the risk is that nothing rejects a low-SNR or off-cell spectrum before it enters the tests."

---

### G11 — Where live and dead cells actually differ: mean spectra and the surviving wavenumbers

**Section:** Statistics / Methods · **Priority:** core · **Type:** measured-data plot, three stacked x-linked panels

**Why this figure exists**
Every Statistics figure in the current catalog explains machinery — the permutation null, the max-statistic FWER correction, the equivalence margin, the co-primary raw/preprocessed doctrine — and not one of them shows a spectrum. A Raman audience reads a paired mean-spectra plot before it reads anything else; without it, the whole Statistics section is grammar with no sentence, and a reviewer has no way to judge whether the corrections are protecting a real signal or a flat line. This figure is the sentence: two measured group means, the difference underneath, and the wavenumbers that survive correction shaded in place. It rescues the correction-method figures (they finally have a result to correct) and it gives the ML section's modest live/dead numbers a physical referent. It is also the one figure that makes the co-primary RAW + PREPROCESSED decision visible rather than asserted, because both difference arms are drawn.

**The one takeaway**
*Where live and dead cells differ is narrow: only [PLACEHOLDER — presenter to supply] of 668 tested wavenumbers survive max-statistic FWER at α = 0.05 — the shaded bands, not the whole spectrum.*

**What it must show**
- **Two group mean spectra**, preprocessed arm, over the full processed window **370–3100 cm⁻¹** (`configs/config.yaml` → `preprocess.crop_range: [370.0, 3100.0]`). Group A = the FL1-negative / live population, Group B = the FL1-positive / dead population. Group names are user-typed, not hard-coded: they come either from the Explore **Fluorescence Gate** box's `≤ line:` and `> line:` name fields (defaults `negative` / `positive`, `src/raman/app/explore_window.py`) or from the Explore group-name box (placeholder text `group name e.g. live`) plus **Name This Group**. Use the presenter's literal labels.
- **±1 SD envelope on each mean** — the app's top plot is labelled `Group mean ± std` (`src/raman/analysis/group_stats_panel.py`), so this is standard deviation, not standard error, and the figure must say so.
- **y-axis unit, preprocessed arm:** `Intensity (L2-normalised, unitless)` — `norm_method: "l2"`, per-spectrum L2 vector norm (`configs/config.yaml`, `src/raman/imaging/preprocess.py`). Never write a bare "Intensity".
- **Difference trace, preprocessed:** `Δ = mean_B − mean_A` — this is literally the test statistic (`group_stats.PermResult.delta`, "observed mean_B - mean_A").
- **Difference trace, raw (co-primary):** the same Δ computed on truly-raw, background-subtracted per-cell means, cropped by `searchsorted` to the *identical* wavenumber window (`src/raman/analysis/coprimary.py`). y unit `Δ intensity (CCD counts)`. Preprocessing recorded as `none (raw intensities - no baseline, denoise, or normalization)` (`raman.core.provenance.RAW_ARM_NOTE`).
- **Significance shading on both difference panels:** contiguous runs of wavenumbers where `fwer_sig` is True, i.e. `|Δ| > fwer_threshold`, the (1−α) quantile of the max-|Δ| permutation null (`group_stats._finalize`). The correction actually shown must be named in words.
- **±FWER threshold guide lines** on the preprocessed difference panel — the app draws these whenever the correction combo is `Max-stat FWER` (`_draw_diff_on`, `src/raman/app/napari_explorer.py`).
- **Six assigned bands marked on the shared x-axis**, verbatim from `configs/config.yaml` → `sanity_bands`, name and centre and half-width: `Phe ring-breath 1004 ± 12`, `Nucleic acid 1093 ± 15`, `Amide III / NA 1340 ± 20`, `Lipid CH2 bend 1440 ± 15`, `Amide I 1660 ± 20`, `CH stretch 2900 ± 80`. Citation line for these, verbatim from the config comment: *Movasaghi et al. 2007 (Appl. Spectrosc. Rev.) + standard cell-Raman literature*.
- **n-chip:** `n = [PLACEHOLDER — presenter to supply] live cells · [PLACEHOLDER — presenter to supply] dead cells · single batch`. Both counts are printed live by the app's status line as `res.n_a` / `res.n_b`.
- **Test-parameter chip:** `two-tailed permutation, N = [PLACEHOLDER — presenter to supply] relabelings · max-statistic FWER · α = 0.05 · 668 wavenumbers tested`. N defaults to 5000 in the spin box; α defaults to 0.05. The 668 figure is the operator's real crop of the detector's 1024 native channels, with no decimation, binning, or resampling anywhere (`RESEARCH_NOTEBOOK.md`, "Wavenumber coverage — investigated, not a bug"); a synthetic well elsewhere in the notebook crops to 667, so read the real number off the app's busy message, `Running N permutations over {n} wavenumbers…`.
- **Concordance chip:** `Preprocessed [PLACEHOLDER] sig · Raw [PLACEHOLDER] sig · agree on [PLACEHOLDER]` — the app composes exactly this triple in its status line and refuses the agreement count when the two axes differ.

**Layout**
Three panels, full live width (12.23 in), stacked, sharing one x-axis, x-linked exactly as the app links them.

- **Panel A** — `y = 1.30 in` to `y = 4.10 in` (2.80 in tall). x = `Raman shift (cm⁻¹)`, linear, 370 → 3100, no axis break. Major ticks and labels at 500, 1000, 1500, 2000, 2500, 3000; no minor ticks. y = `Intensity (L2-normalised, unitless)`, 4 ticks maximum, left spine only, no top/right spine, no box, no gridlines. Two mean traces plus their SD envelopes. Direct labels ride the traces at their widest vertical separation — no legend box.
- **Panel B** — `y = 4.30 in` to `y = 5.55 in` (1.25 in tall). y = `Δ preprocessed = B − A (L2-normalised, unitless)`, symmetric about zero, 3 ticks (−max, 0, +max), the zero tick explicitly labelled. Zero line, Δ curve, ± threshold guides, significance shading.
- **Panel C** — `y = 5.70 in` to `y = 6.45 in` (0.75 in tall, deliberately the shortest). y = `Δ raw = B − A (CCD counts)`, same symmetric-about-zero treatment. Zero line, Δ curve, significance shading. No threshold guides here (they would crowd a 0.75 in strip).
- **Band rail:** six 1 px vertical hairlines running from Panel A's top through Panel C's baseline at 1004, 1093, 1340, 1440, 1660, 2900 cm⁻¹, behind all data. Their names sit in one row along the top inside edge of Panel A, rotated 0°, staggered on two baselines where 1004/1093 and 1340/1440 would collide.
- **Chips:** n-chip top-left inside Panel A's padding; test-parameter chip immediately beneath it; concordance chip top-left inside Panel C.
- **Locator inset:** bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge 0.10 in above the takeaway strip. Active run = the statistics stage of the **RE-JOIN** phase; caption `S## · RE-JOIN`, with `##` read off F19's rail — do not invent a stage number.
- **Takeaway strip** from y = 6.65 in, 3 px left rule in `SIG` `#6A3D9A`.

**Color & style application**
- **Live / FL1-negative mean:** `RAMAN-532` `#17A81A`, solid 2 px, with a **filled** ±1 SD ribbon in `RAMAN-532` at 15 % tint. This is a measured Raman spectrum, so it takes the reserved Raman green.
- **Dead / FL1-positive mean:** `FL1` `#2E74D9`, solid 2 px, with an **unfilled** ±1 SD envelope drawn as two 1 px `FL1` lines. `FL1` is legal here because the group is *defined by* the Fixable Blue live/dead readout. Green (L* ≈ 58) and blue (L* ≈ 50) are only 8 L* apart, so the redundant encoding is mandatory and is carried by **fill state** (filled ribbon vs open envelope) plus **direct labels** — do not rely on hue.
- **Δ curves (Panels B and C):** 1.5 px `NEUTRAL-4` `#6B7480` over non-significant stretches; the *same* curve redrawn at 2 px in `SIG` `#6A3D9A` over significant stretches, with a filled 3 px `SIG` disk at each significant wavenumber (`SIG` is always solid fill + filled marker).
- **Significance shading:** vertical bands spanning each contiguous significant run, `SIG` at 22 % tint `#E1D8EC`, drawn behind the curve, full panel height.
- **Zero line:** 1 px `RULE` `#C7CDD6`, dashed `4,3`.
- **±FWER threshold guides:** 1 px `INK-2` `#5B6572`, dotted `1,3`.
- **Band rail hairlines:** 1 px `RULE` `#C7CDD6`. Band names in ANNOTATION, `INK-2`.
- **Chips:** `PANEL` `#F5F7FA` fill, 1 px `RULE` border, text `INK-2`, ANNOTATION.
- **Deliberate divergence from the app's on-screen colours — do not "correct" it back.** The app colours each tested wavenumber by direction × significance using tab10 green `#2C9F2C` for a significant increase and tab10 red `#D62728` for a significant decrease (`src/raman/analysis/diff_display.py`), and the app's mean plot uses tab10 blue/red for A/B. The deck forbids green-versus-crimson as the two arms of one binary contrast (deuteranopia convergence), so direction is re-encoded by **position relative to the zero line** — which the difference panels already carry — and significance alone takes `SIG` purple. Likewise the app's orange `±threshold` guides map to `INK-2` dotted, because orange is not in this deck.
- **Motifs reused:** spectrum sparkline conventions (x = Raman shift increasing left→right, no fill under the curve, no plot box) scaled up to full panels.

**Annotations & callouts**
- Title: `Where live and dead cells actually differ`
- Section tag, right-aligned on the title baseline: `STATISTICS`
- Figure ID, above the section tag: `G11`
- Panel A y-title: `Intensity (L2-normalised, unitless)`
- Panel A trace labels: `Live (FL-negative), mean ± 1 SD` and `Dead (FL-positive), mean ± 1 SD` — replace `Live` / `Dead` with the presenter's literal gate or group names.
- Panel B y-title: `Δ preprocessed = B − A (L2-normalised, unitless)`
- Panel C y-title: `Δ raw = B − A (CCD counts)`
- Shared x-title: `Raman shift (cm⁻¹)`
- Band rail labels: `Phe 1004`, `PO₂⁻ 1093`, `Amide III 1340`, `Lipid CH₂ 1440`, `Amide I 1660`, `CH stretch 2900`
- Shading label, once, on the leftmost shaded run in Panel B, with a leader line: `significant after max-statistic FWER, α = 0.05`
- Threshold-guide label, on the upper guide only: `± FWER threshold from the max-|Δ| null`
- n-chip: `n = [PLACEHOLDER — presenter to supply] live · [PLACEHOLDER — presenter to supply] dead · single batch`
- Test chip: `Two-tailed permutation · N = [PLACEHOLDER — presenter to supply] relabelings · max-statistic FWER · α = 0.05 · 668 wavenumbers tested`
- Concordance chip in Panel C: `Preprocessed [PLACEHOLDER — presenter to supply] sig · Raw [PLACEHOLDER — presenter to supply] sig · agree on [PLACEHOLDER — presenter to supply]`
- Provenance footnote, ANNOTATION, `INK-2`, bottom-left above the takeaway strip: `Band assignments: Movasaghi et al. 2007 (Appl. Spectrosc. Rev.) + standard cell-Raman literature · crop 370–3100 cm⁻¹, no decimation`
- Co-primary note, ANNOTATION, `INK-2`, immediately under Panel C: `Raw and preprocessed are reported CO-PRIMARY: the stain is UV-excited, so raw carries no 532 nm stain-fluorescence artifact.`
- Takeaway strip: `Where live and dead cells differ is narrow: only [PLACEHOLDER — presenter to supply] of 668 tested wavenumbers survive max-statistic FWER at α = 0.05 — the shaded bands, not the whole spectrum.` If the run instead yields a broad, non-band-specific raw difference, the app itself says so ("The raw difference is broad — an overall-amplitude effect, not band-specific"); in that case swap the takeaway to `The raw arm differs broadly in amplitude; only the preprocessed arm localises the difference to bands.` and keep everything else.

**Deliberately omitted**
- The p-value trace and any `*`/`**`/`***` ladder — significance is already encoded by shading plus the drawn threshold.
- The Permutation-FDR and Raw-p arms — one correction is stated in words; showing three inflates the panel past the object budget.
- The preprocessing-sensitivity panel and its variant list — that is its own figure, not a second sentence here.
- Per-cell spectral spaghetti behind the means — 2,000-odd traces destroy the ±1 SD envelope that carries the uncertainty.
- The app's pyqtgraph legend box and dot legend — every trace is directly labelled.

**Data / assets needed**
**This figure can be produced from the app as it exists today — it is not a target-state mock.** Two of its three panels come straight out of a saved artifact; Panel A needs one extra step, flagged below.

1. **Launch:** `python src/raman/app/napari_explorer.py --config configs/config.yaml` (or `Launch Raman Explorer.bat`). Open the session `.zip` for a well that has band results.
2. **Navigate:** menubar → **Results** → tab **Group Stats** (tab order in `src/raman/analysis/analysis_panel.py`: Ask · Clustering · Heatmap · **Group Stats** · Band Assignments · Field Reconstruction · Shape Clusters).
3. **Set the controls, row 1 left→right** (`src/raman/analysis/group_stats_panel.py`): `Group by:` → `Fluorescence Gate` if the labels came from the acquisition FL gate, otherwise `Named groups`; `A (ref):` → the live/FL-negative label; `B:` → the dead/FL-positive label; correction combo → `Max-stat FWER`; `N=` spin → raise from its 5000 default to 10000 (range 200–500000); `α=` → 0.05.
4. **Row 2:** optionally tick `Sensitivity across preprocessing variants`, then press **Run Permutation Test**. While it runs, the status bar reads `Running {N} permutations over {n} wavenumbers…` — **copy that `n`**, it is the true tested-wavenumber count for this well.
5. **Copy the finished status line verbatim.** It is the sole source of every number in the figure's chips: `{A} (n=…) vs {B} (n=…) · N=… · FWER @ α=0.05 — Preprocessed: … sig · Raw: … sig · agree on …`. Expand the **What this means** box for the plain-language sentences.
6. **Press `Save Result → Session`, then save the session.** The numbers land in the session `.zip` at `manifest.json → "display" → "group_stats_result"`. Keys: `wavenumbers`, `delta`, `p_raw`, `fwer_sig`, `fdr_sig`, `effect_size`, `effect_kind`, `params` (`preprocessing`, `grouping`, `group_a`, `group_b`, `correction`, `n_perm`, `alpha`, `n_a`, `n_b`, `fwer_threshold`, `test`, `git_commit`, `saved_at`), plus the co-primary `raw` block (`wavenumbers`, `delta`, `p_raw`, `fwer_sig`, `fdr_sig`, `fwer_threshold`, `preprocessing`) and, if ticked, `sensitivity_agreement` / `sensitivity_variants`. **Panels B and C are fully determined by this JSON** — plot `delta` vs `wavenumbers`, shade where `fwer_sig == 1`, draw ± `params.fwer_threshold`, then repeat for the `raw` block.
7. **Gap to know about — Panel A is not in the saved artifact.** `group_stats_result` stores only `delta = mean_B − mean_A`, never the two group means. Two ways to get Panel A:
   - **(a) Screenshot** the Group Stats tab's top plot (`Group mean ± std`). Fast, but it arrives in pyqtgraph styling with tab10 blue/red traces, which violates the deck palette and would have to be recoloured by hand.
   - **(b) Recompute the means offline — recommended.** Locate the merged band-results npz: run `python tools/inspect_session.py "<session>.zip"`, which prints whether `band_results.npz` is bundled in the zip and what external path `manifest["display"]["band_results_npz"]` points to. Read it with `raman.session.pointlist_results.read_merged_npz(path)`; the arrays are `spectra` (per-cell **raw** means, CCD counts), `cell_ids`, `wavenumbers`, `group_cell_ids`, `group_labels` (and the per-point block). Rebuild the preprocessed matrix with `raman.imaging.preprocess.preprocessor_from_config(cfg)` on `configs/config.yaml` — despike → crop → arPLS baseline → Savitzky-Golay → L2 — then take `X[mask_live].mean(0)`, `.std(0)`, `X[mask_dead].mean(0)`, `.std(0)`. This yields live vector text in the deck's own styling and is reproducible from the session alone. Write that script into the presenter's own scratch directory; the repo is read-only for this task.
8. **Band table:** `configs/config.yaml` lines 39–47, key `sanity_bands` — copy the six `name` / `center` / `hw` triples verbatim; the citation is the comment on line 40. For richer per-band provenance (`lo_cm1`/`hi_cm1`, `biomolecule`, `mode`, `source`, `source_confidence`, `n_sources`) use `src/raman/analysis/chem_priors/band_assignments.json`, which is what the Results → **Band Assignments** tab displays. Note that file's own caveat: literature Raman *shifts* transfer to 532 nm, relative *intensities* do not — so never annotate the band rail with expected peak heights.
9. **Processed axis:** `configs/config.yaml` → `preprocess.crop_range: [370.0, 3100.0]`, applied in `src/raman/imaging/preprocess.py` (crop runs before despike, by design). The raw arm is cropped to the same window by `searchsorted` in `src/raman/analysis/coprimary.py`, so Panels B and C are per-wavenumber comparable — but check the app's own guard: if it printed "raw/preproc wavenumber axes differ — not per-wn comparable", drop the concordance chip rather than reporting an agreement count.
10. **Co-primary arms shown:** Panel A is the **preprocessed** arm only — that matches the app, whose mean plot is explicitly documented as using the preprocessed spectra. The co-primary requirement is discharged by drawing **both** difference arms (B preprocessed, C raw) and the concordance chip, exactly as the app stacks them.

**Prompt for a graphics AI**
Draw a flat, vector, 13.333 × 7.5 in slide figure titled "Where live and dead cells actually differ", section tag "STATISTICS" right-aligned, ID "G11" above it. Three stacked x-linked panels share one axis "Raman shift (cm⁻¹)" from 370 to 3100 with ticks at 500/1000/1500/2000/2500/3000. Top panel (2.8 in tall), y-title "Intensity (L2-normalised, unitless)": two overlapping mean Raman spectra — one solid 2 px green #17A81A with a filled 15 % green ±1 SD ribbon, labelled "Live (FL-negative), mean ± 1 SD"; one solid 2 px blue #2E74D9 with an unfilled envelope of two 1 px blue lines, labelled "Dead (FL-positive), mean ± 1 SD". Middle panel (1.25 in), y-title "Δ preprocessed = B − A (L2-normalised, unitless)": a difference curve in grey #6B7480, dashed grey #C7CDD6 zero line, dotted #5B6572 ±threshold guides, and four narrow vertical purple #E1D8EC shaded runs where the curve is redrawn 2 px in #6A3D9A. Bottom panel (0.75 in), y-title "Δ raw = B − A (CCD counts)": same treatment, no guides. Six 1 px grey hairlines at 1004, 1093, 1340, 1440, 1660, 2900 cm⁻¹ run behind all panels, labelled "Phe 1004", "PO₂⁻ 1093", "Amide III 1340", "Lipid CH₂ 1440", "Amide I 1660", "CH stretch 2900". Inter typeface, no gridlines, no legend box, no shadows. Bottom strip: a 3 px #6A3D9A left rule and the sentence "Where live and dead cells differ is narrow: only [PLACEHOLDER — presenter to supply] of 668 tested wavenumbers survive max-statistic FWER at α = 0.05 — the shaded bands, not the whole spectrum."

---
