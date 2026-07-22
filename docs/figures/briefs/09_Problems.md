# Problems — 13 figures

| ID | Status | Priority | Title |
|---|---|---|---|
| F90 | KEEP | core | One cell, counted twice: the tiling seam that duplicated spindly cells |
| F91 | KEEP | core | The pasted minus sign that vanished - and why the 0.9 um error was the dangerous one |
| F92 | KEEP | core | The curved-to-flat focus regression: what a 3-parameter plane cost, in micrometres |
| F93 | KEEP | core | A band index is not a physical band: excluding one cell renumbered every focal band |
| F94 | KEEP | core | A cosmetic try-block that could change the background subtraction of every spectrum |
| F95 | KEEP | core | One cell, three different 'the' spectra: an aggregation order nobody has chosen |
| F96 | KEEP | core | One NaN pixel manufactured a significant band - and switched the FWER correction off |
| F97 | KEEP | deep | Reproducible by luck vs by construction: the unseeded PCA behind an exported cluster label |
| F98 | KEEP | supporting | Two cache keys that lied: 512 bytes of a 33.8 MB matrix, and a recycled memory address |
| F99 | KEEP | supporting | The label is the bottleneck: the fluorescence readout is partly sample tilt |
| F100 | KEEP | deep | Compositional closure: L2 normalization makes biomolecule scores move against each other |
| F101 | KEEP | core | A pre-registered gate that fired: the chemical feature that did not ship |
| F102 | KEEP | supporting | The benchmark that measured half the work: 'Open well' costs 36 s, not 12.6 s |

---

### F90 — One cell, counted twice: the tiling seam that duplicated spindly cells

**Section:** Problems · **Priority:** core · **Type:** before/after micrograph pair with the measured threshold sweep beside it

**Why this figure exists**

The audience has just been told that segmentation produces the cell table that everything downstream stands on — areas, the Explore gating plot, and the stage coordinates the microscope is driven to. This figure answers the question they should be asking: *how do you know each row of that table is one cell?* It shows that the standard de-duplication rule (`centroid-in-core`) is only valid on a cell the block saw whole, and that a cell clipped by the tiling has a centroid pulled away from the cut — far enough, above 2 × the halo, to land inside the neighbour's core, so both blocks keep it. Without this slide, the segmentation section reads as solved plumbing, and the audience has no way to calibrate why the fix deliberately *loses* a small number of oversized cells rather than reassembling them. It also carries the deck's cleanest demonstration that the defect is not neutral: an axis-aligned bounding box is mostly empty space for a diagonal spindly pHDF and tight around a round Huh7, so both the bug and the three rejected fixes are biased against exactly the cell type the platform cares about.

**The one takeaway**

*Above 2 × the halo, a clipped cell's centroid lands in the neighbour's core, so one physical cell enters the table twice with two partial areas that sum above the truth.*

**What it must show**

Every value below is verified in-repo at the cited path; nothing is estimated.

- **The reproduction, exactly as run.** A 20 × 100 px bar straddling a seam, `block = 200 px`, `margin = 20 px`, returns **two cells of 1400 px² each against a true area of 2000 px²** — the fragments *sum above* truth because the halo overlap is counted twice. Source: `RESEARCH_NOTEBOOK.md:624-627` (entry `2026-07-20 — One cell across a tiling seam was counted twice, with two wrong areas`, lines 604-761); restated in `src/raman/imaging/test_seam_truncation.py:13-14` and in the code comment at `src/raman/imaging/segment_mosaic.py:188-193`.
- **The derived sum:** 1400 + 1400 = **2800 px² vs 2000 px² truth = +40 % overcount**. Arithmetic on the measured values, not a new measurement — label it as such.
- **Where the two centroids land.** Fixture geometry (`test_seam_truncation.py:22-23,58-63`: `W = H = 400`, `BLOCK = 200`, bar centred at `cx = 200`): Block 1's read region is x ∈ [0, 220], so its fragment is x ∈ [150, 220] → centroid **x = 185 px**, inside core [0, 200). Block 2's read region is x ∈ [180, 400], so its fragment is x ∈ [180, 250] → centroid **x = 215 px**, inside core [200, 400). The true centroid is **x = 200 px**, exactly on the seam. These two centroid positions are *derived from the published fixture* and are exactly consistent with the measured 70 × 20 = 1400 px² fragments — mark the derivation in speaker notes, not on the slide.
- **The measured threshold sweep — the only sweep points that exist.** `RESEARCH_NOTEBOOK.md:626-628`: with `margin = 20 px`, a 40 px cell is correct and a 60 px cell duplicates; with `margin = 40 px`, an 80 px cell is correct and a 100 px cell duplicates. The threshold is **exactly 2 × margin**. Do not draw points between these.
- **Why it is not hypothetical.** The app sets `margin = max(128, int(round(diam))) if diam else 128` — `src/raman/targeting/targeting_segmentation.py:285` — so the real trigger is a cell longer than **≈ 256 px** crossing a seam. Notebook wording, quotable: round Huh7 are comfortably safe; spindly pHDFs at typical brightfield magnification are not (`RESEARCH_NOTEBOOK.md:630-632`). The µm equivalent of 256 px is **[PLACEHOLDER — presenter to supply]** (the repo pins only `fl_um_per_px: 0.353` at `configs/config.yaml:95`, which is the fluorescence scale, not the BF mosaic scale).
- **The blast radius, in one line.** Ids stay contiguous, both areas look plausible, and each fragment feeds `art["area"]` (`src/raman/app/explore_window.py:1337-1343`), the Explore `Cell Area × Fluorescence Intensity` gating plot and the results snapshot, and is *independently targeted* — so one physical cell can be acquired twice under two ids at two stage coordinates (`RESEARCH_NOTEBOOK.md:634-637`).
- **The shipped fix.** `_touches_artificial_edge` (`src/raman/imaging/segment_mosaic.py:53-63`) marks any label whose bbox reaches a read-region edge that is **not** a mosaic edge as a fragment; the centroid-in-core test is applied only to non-fragments (`:197-200`). Cells clipped by the outer mosaic frame are truncated by the specimen, not by us, and keep the old behaviour.
- **The honest cost.** A cell no block saw whole is **reported, not reconstructed**: absent from the table, with a warning naming the count and the halo (`:202-211`).
- **Three identity heuristics rejected, not tuned** (`src/raman/imaging/segment_mosaic.py:85-92`): bbox intersection (one cell returned as several; two diagonal cells merged), bbox containment (silently *deleted* cells), IoU inside the bbox window (two touching cells score **1.000** and merge; a thin diagonal process with 2 px of run disagreement scores **0.204** and splits — wrong in both directions, so no threshold fixes it).
- **Provenance chip (mandatory).** There is **no micrograph** of this defect. The before/after pair is the synthetic bar fixture that was actually run, so it is measured but not imagery: it must carry `SYNTHETIC FIXTURE — test_seam_truncation.py` and must not be presented as a brightfield crop.

**Corrections to the source material — do not put these on the slide**

- The research card's notebook line numbers (483-598) are stale; the entry now lives at **`RESEARCH_NOTEBOOK.md:604-761`**. The file is newest-first and is still growing — re-grep the phrase `counted twice` rather than trusting a line number.
- The card's "**21 seam tests**, mutation-proved twice; reverting either identity rule to bbox overlap turns 3 RED" describes the *withdrawn reassembly version*. The shipped `src/raman/imaging/test_seam_truncation.py` is 176 lines and holds **8 tests**, and there are no identity rules left to revert. If a test count is shown at all, show 8 and cite the file. The mutation claim that still holds is the one the file itself pins: `test_no_duplicate_survives_for_cells_within_the_halo` (`:167-176`) and `test_a_cell_larger_than_the_halo_is_REPORTED_not_reconstructed` (`:140-155`).
- The card says the fix recovers "one representative per real cell tagged `truncated`". The shipped code does not: `truncated` survives only as an allowed key in a test assertion (`:119`) and is never written. Draw the empty table, not a recovered row.

**Layout**

Three equal panels, `4 + 4 + 4` columns, read strictly left → right. Body from y = 1.30 in to y = 5.90 in (4.60 in tall) so the mandatory locator inset can sit clear beneath panel C. Panel widths 3.88 in with 0.30 in gutters: **A** x 0.55–4.43, **B** x 4.73–8.61, **C** x 8.91–12.79. Each panel `PANEL` fill, 1 px `RULE` border, 0.18 in inner padding. Panel letters `A` `B` `C` at HEAD 600, `INK`, outside the box top-left.

*Panel A — "Before · margin = 20 px" (top 2.9 in diagram, bottom 1.4 in ledger).*
Draw a 400 × 240 px field of view mapped to the panel width, orthographic and flat. One vertical 1 px `INK` dotted rule at **x = 200 px** labelled `block seam`. Two lanes beneath it labelled `Block 1 core  x ∈ [0, 200)` and `Block 2 core  x ∈ [200, 400)`, each a `PANEL`-fill band with a 1 px `RULE` top edge. A `NEUTRAL-1` band spanning x ∈ [180, 220] carries an `INK-2` dimension line reading `overlap halo = 2 × 20 px`. One spindly cell glyph (2 px `CELL-EDGE` stroke, `BF` `#E9EBEE` fill) drawn as a 100 × 20 px horizontal spindle spanning x ∈ [150, 250]. Three markers on the cell's midline: the true centroid at x = 200 as an `INK` filled disk, and two fragment centroids at x = 185 and x = 215 as `PROBLEM` filled squares, each with a short leader into the core lane it wrongly landed in.
Ledger beneath, a rule-only 3-column table (no box): header `id · area (px²) · targeted`; rows `k · 1400 · ●` and `k+1 · 1400 · ●` both in `PROBLEM`; then a single summary line `Σ 2800 px²   truth 2000 px²   +40 %` with `+40 %` at LABEL 500 in `PROBLEM`.

*Panel B — "After · same cell, same margin".* The identical diagram, redrawn with only three changes: (1) a 2 px `FIX` tick at each point where a fragment's bbox meets its block's read edge, with one leader reading `bbox reaches a read edge that is not a mosaic edge`; (2) the two fragment centroids redrawn as `EXCLUDED` 45°-hatched markers with an `✕`, labelled once `centroid not used`; (3) the ledger replaced by an empty table with the header row only, one `INK-2` line `no rows`, and beneath it the literal log warning in JetBrains Mono ANNOTATION.

*Panel C — the measured threshold sweep (top 2.6 in) over the rejected-heuristics strip (bottom 1.7 in).*
Plot area only — no frame, no top or right spine, no gridlines. x-axis `Cell length along the cut axis (px)`, range 0–160, ticks 0, 40, 80, 120, 160. y-axis `Rows in the cell table for one physical cell (n)`, range 0–2.4, ticks 0, 1, 2. Two directly-labelled step series (state before the fix): **`margin = 20 px`** solid `INK` step through (40, 1) → (60, 2) → (100, 2); **`margin = 40 px`** dashed `INK` step through (80, 1) → (100, 2). Markers encode the verdict, not the series: n = 1 is an `INK` filled disk, n = 2 is a `PROBLEM` filled square. Two vertical dotted `RULE` rules at x = 40 and x = 80, each labelled `2 × margin`. One callout on the margin-20 point at (100, 2). One line of ANNOTATION beneath the axis for the real-world scale.
Rejected strip: a `RULE` hairline, the head `Three identity heuristics rejected, not tuned`, then three ANNOTATION rows, each a small `PROBLEM` `✕` + a mono name + one clause; closing line in `INK-2`.

*Chrome.* Title band top-left; `PROBLEMS` right-aligned in ANNOTATION caps; `F90` in ANNOTATION mono above it. `Problem badge` (filled `PROBLEM`, white `!`) top-left of panel A; `Fix badge` (filled `FIX`, white `✓`, word `FIXED`) top-left of panel B. Provenance chip bottom-left at y ≈ 6.1 in. Locator inset bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y = 6.55 in. Takeaway strip full width from y = 6.65 in, 0.45 in tall, 3 px left rule in `PROBLEM`.

**Color & style application**

- `CELL-EDGE` `#E8B10A` — the cell glyph outline in both panels, 2 px closed stroke, nothing else.
- `BF` `#E9EBEE` fill / `#8C9196` stroke — cell interior and the field of view.
- `PROBLEM` `#C0392B` — the two wrong fragment centroids, the two duplicate table rows, `+40 %`, every n = 2 marker in the sweep, the three rejection `✕` glyphs, the problem badge, the takeaway strip rule.
- `FIX` `#0F766E` — only the two fragment-detection ticks in panel B and the `FIXED` badge. It never appears as an area fill, so it cannot be confused with `NUCLEUS` (which is absent here).
- `EXCLUDED` `#98A1AC` + 45° hatch + `✕` — the two centroids the fixed code refuses to use. Hatch angle 45° per the fixed convention.
- `INK` `#1F2937` — true centroid, seam rule, axes, series steps, correct n = 1 markers. `INK-2` `#5B6572` — dimension lines, units, the log string, all annotation.
- `RULE` `#C7CDD6` / `NEUTRAL-1` `#DDE1E7` — core-lane borders, the halo band, the two `2 × margin` verticals, table rules.
- `SOFTWARE` `#46618C` — active segment of the locator rail only.
- Deliberately absent: `RAMAN-532`, `FL1`, `FL2`, `NUCLEUS`, `SIG`, `EQUIV`. No laser, no stain, no statistics live in this figure, so no reserved hue is borrowed for emphasis.
- Motifs reused: **cell glyph** (spindly pHDF variant), **problem badge**, **fix badge**, **dimension line with a real unit**, **dataflow-free flat orthographic drawing** (no perspective, no shadow).
- Redundant encoding: colour is never alone. Correct vs duplicated = disk vs square *and* `INK` vs `PROBLEM` *and* y-position. The two sweep series = solid vs dashed *and* direct labels. Used vs refused centroid = solid vs 45°-hatch-with-`✕`.

**Annotations & callouts**

- Title: `One cell, counted twice: the tiling seam that duplicated spindly cells`
- Panel A head: `A  Before — margin = 20 px`  ·  Panel B head: `B  After — same cell, same margin`  ·  Panel C head: `C  Measured threshold sweep`
- Panel A: `block seam` · `Block 1 core  x ∈ [0, 200)` · `Block 2 core  x ∈ [200, 400)` · `overlap halo = 2 × 20 px` · `true centroid x = 200 px` · `fragment centroid x = 185 px → kept by Block 1` · `fragment centroid x = 215 px → kept by Block 2`
- Panel A ledger: `id · area (px²) · targeted` / `k · 1400 · ●` / `k+1 · 1400 · ●` / `Σ 2800 px²   truth 2000 px²   +40 %`
- Panel A badge: `!  One physical cell, two table rows, two acquisition targets`
- Panel B: `bbox reaches a read edge that is not a mosaic edge → fragment` · `centroid not used` · `no rows` · badge `✓ FIXED` · mono log line: `1 cell(s) were cut by the segmentation tiling in every block and could not be measured whole … larger than the 20 px halo; raising the cell-diameter setting raises the halo with it.` · one `INK-2` note: `Cells within 2 × margin are still counted exactly once, with their exact area.`
- Panel C axes: `Cell length along the cut axis (px)` · `Rows in the cell table for one physical cell (n)`
- Panel C in-plot: `margin = 20 px` · `margin = 40 px` · `2 × margin` (×2) · callout at (100, 2): `1400 + 1400 = 2800 px²  vs truth 2000 px²`
- Panel C below-axis line: `App default: margin = max(128, round(diameter)) px → duplication above ≈ 256 px. Round Huh7 are comfortably safe; spindly pHDFs at typical brightfield magnification are not.`
- Panel C strip: head `Three identity heuristics rejected, not tuned` / `✕ bbox intersection — one cell returned as several; two diagonal cells merged` / `✕ bbox containment — silently deleted cells` / `✕ IoU in the bbox window — touching cells score 1.000 (merge); a 2 px run disagreement scores 0.204 (split)` / closing: `Wrong in both directions — no threshold fixes it. So the fix reports, and does not reconstruct.`
- Provenance chip: `SYNTHETIC FIXTURE — test_seam_truncation.py · segment_mosaic.py`
- Locator caption: `S07 · REGISTER` *(matches the F70 address table's `S07 · REGISTER / imaging → segment_mosaic.py`; confirm against F19's final rail before printing.)*
- Takeaway: `Above 2 × the halo, a clipped cell's centroid lands in the neighbour's core — one cell, two rows, two areas that sum above the truth.`

**Deliberately omitted**

- The full downstream chain (`art["area"]` → gating plot → results snapshot → export) — it is a second takeaway and belongs to its own figure; one line in panel A carries it.
- The four-block corner case and the multi-block spanning cell — real test cases, but they add geometry without changing the claim.
- Any test count, RED/GREEN mutation ledger, or CI language — the source card's numbers are stale and the slide does not need them.
- The proposed proper fix (re-read a crop centred on the fragment and re-segment) — it is unbuilt, so it would need a BUILD-STATUS stripe and would dilute a Problems slide into a Planning one.
- The legacy-data caveat (pre-fix wells may hold duplicates, signature = adjacent bboxes meeting at a multiple of the block size) — a speaker-notes line, not a graphical object.

**Data / assets needed**

None — fully vector and drawable today. There is **no micrograph and none should be substituted**: the reproduction is the synthetic fixture at `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\src\raman\imaging\test_seam_truncation.py` (`_bar`, `BLOCK = 200`, `W = H = 400`), and the drawing must be labelled as such. All fixed strings and constants are verified read-only at `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\src\raman\imaging\segment_mosaic.py:53-63,85-92,188-193,197-200,202-211`, `…\src\raman\targeting\targeting_segmentation.py:285`, `…\src\raman\app\explore_window.py:1337-1343`, and `…\RESEARCH_NOTEBOOK.md:604-761`. The presenter must supply exactly two things: **(1)** the µm equivalent of the ≈ 256 px trigger length at the brightfield magnification actually used — drawn as `[PLACEHOLDER — presenter to supply]` until then, since the repo fixes only the FL scale; **(2)** confirmation of the locator stage index `S07 · REGISTER` against F19's canonical rail. Optional for speaker notes only: re-run the fixture to regenerate the sweep points (`PYTHONPATH=src pytest src/raman/imaging/test_seam_truncation.py`) — not required to draw the figure, and out of scope for a read-only session.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide, white `#FFFFFF`, Inter type, mono for identifiers, nothing under 13 pt, no shadows, gradients or 3D. Title top-left: "One cell, counted twice: the tiling seam that duplicated spindly cells"; "F90" and "PROBLEMS" top-right in grey `#5B6572`. Three equal panels left to right, fill `#F5F7FA`, 1 px `#C7CDD6` border. Panel A "Before — margin = 20 px": a flat field with a dotted vertical seam at x = 200 px, two labelled core lanes, a grey `#DDE1E7` band marked "overlap halo = 2 × 20 px", and one spindly 100 × 20 px cell outlined 2 px amber `#E8B10A` with `#E9EBEE` fill crossing the seam; a dark `#1F2937` disk marks "true centroid x = 200 px" and two crimson `#C0392B` squares mark fragment centroids at x = 185 and x = 215. Beneath, a rule-only table: two crimson rows "k · 1400" and "k+1 · 1400", then "Σ 2800 px²  truth 2000 px²  +40 %". Panel B repeats the drawing with teal `#0F766E` ticks where each fragment meets a read edge, the two centroids redrawn as grey 45°-hatched ✕ markers, an empty table and a mono warning line. Panel C: a step plot, x "Cell length along the cut axis (px)" 0–160, y "Rows in the cell table for one physical cell (n)" 0–2; solid series "margin = 20 px" and dashed "margin = 40 px", dark disks at n = 1 and crimson squares at n = 2, dotted verticals at x = 40 and x = 80 labelled "2 × margin"; below it three crimson ✕ rows of rejected heuristics. Bottom: a 3 px `#C0392B` rule and the takeaway sentence in `#1F2937`.

---

### F91 — The pasted minus sign that vanished - and why the 0.9 um error was the dangerous one

**Section:** Problems · **Priority:** core · **Type:** table-graphic of six paste strings (old value / consequence in um / new behaviour) over an error-magnitude number line marked with the detection thresholds

**Why this figure exists**

Every audience already believes "copy-paste dropped a minus sign" — it costs nothing to explain and it buys the room's attention for the real point. The real point is that this application's landmark stage fields are *scientifically load-bearing*: they are the input to the pixel↔stage similarity fit, and every acquisition target the app writes to the WITec is a bright-field pixel pushed through that transform (`RESEARCH_NOTEBOOK.md:6659–6661`). A dual review asked what happens when those fields are *pasted* rather than typed, and six ordinary paste formats were reproduced returning silently wrong numbers. Without this figure a talk can only say "we found a parser bug"; with it, the audience sees the detection asymmetry — the 1,272 µm error trips the existing 5.0 µm fit gate, while the 0.9 µm decimal-comma error clears every alarm, gets absorbed by least squares, and biases every exported stage target while the reported RMS still looks healthy. It is also the deck's cleanest argument for a design rule that generalises: **refuse, do not guess.**

**The one takeaway**

*The catastrophic paste error announces itself; the 0.9 µm one does not — so the parser was changed to refuse ambiguous input rather than pick an interpretation.*

**What it must show**

Verified against the repo; every value below is real.

- **The six paste hazards, exactly as reproduced** (`RESEARCH_NOTEBOOK.md:6647–6654`, mirrored as a docstring table at `src/raman/targeting/targeting_common.py:82–91` and as one test per hazard in `src/raman/targeting/test_targeting_window_helpers.py:81–111`):

  | Pasted text | Old parser returned | Coordinate error | Now |
  |---|---|---|---|
  | `−636.1` (U+2212 minus) | `636.1` | **1,272 µm** — sign dropped | `-636.1` · normalised |
  | `8280,9` (decimal comma) | `8280.0` | **0.9 µm** silently lost | refused → `None` |
  | `1,234.5` (digit grouping) | `234.5` | 1,000 µm | refused → `None` |
  | `8,280` (digit grouping) | `8.0` | 8,272 µm | refused → `None` |
  | `3.2e3` (scientific) | `3.2` | off by 1000× (3,197 µm) | refused → `None` |
  | `1.2.3` (multi-dot) | `1.2` | not a number at all | refused → `None` |

  *Derivation note for the designer:* the notebook prints `1,272 µm`, `0.9 µm`, `off by 1,000 µm`, `catastrophic`, `off by 1,000×`, `not a number at all`. The magnitudes `8,272 µm` and `3,197 µm` are plain arithmetic on those verified pairs (8280 − 8.0; 3200 − 3.2), not new measurements. `1.2.3` has **no** defined magnitude — never place it on the axis.

- **The old parser, in one line** (`RESEARCH_NOTEBOOK.md:6643`): `re.search(r"[-+]?\d+\.\d+", t) or re.search(r"[-+]?\d+", t)` — ASCII hyphen-minus and ASCII decimal point only, falling through to "first integer run".
- **The single detection threshold, with its real constant:** `landmark_max_rms_residual_um: 5.0` — *"abort the pipeline if fit RMS > this (calibration is too noisy)"* (`configs/config.yaml:163`). The same 5.0 µm value also gates the **held-out (leave-one-out / PRESS) worst residual** before an export is allowed (`src/raman/targeting/targeting_export.py:307–330`). One number, two gates — draw one line.
- **Why the small error still evades the honest gate:** least squares has a breakdown point of zero, so a bad landmark bends the fit toward itself. Measured on the Phase-2 fixture: in-sample RMS **3.814 µm passes ≤ 5** while the held-out residual for the mis-clicked landmark is **10.0 µm** (`targeting_export.py:317–318`). Use as a one-line annotation only.
- **Why U+2212 is not exotic:** it is what most user interfaces, PDFs and spreadsheets emit for a negative number — *"the ordinary result of copying a negative coordinate from almost anywhere"* (`RESEARCH_NOTEBOOK.md:6656–6657`).
- **The structural fix, two arms** (`src/raman/targeting/targeting_common.py`): **normalise** — `_LM_DASHES` translates U+2212, en dash, em dash, U+2010 hyphen and U+2011 non-breaking hyphen to ASCII `-` before matching (line 64, applied line 97); **refuse** — a separator sitting between digits, or scientific notation, returns `None` (lines 109–116). `_lm_stage_from_fields` maps `None` → this landmark has no stage coordinate, so it is simply not fitted and the empty row stays visible in the landmark table (`src/raman/targeting/targeting_registration.py:78–82`).
- **The rule, quoted:** *"A missing landmark is visible; a wrong one is not."* (`RESEARCH_NOTEBOOK.md:6670`).
- **Deliberately not interpreted:** `8280,9` is *not* read as 8280.9 — deciding whether a comma is a decimal separator or digit grouping requires the operator's locale, and guessing wrong writes a wrong coordinate silently (`RESEARCH_NOTEBOOK.md:6676–6678`).
- **Standing data caveat (still open):** *"Sessions whose landmark stage coordinates were entered by pasting a negative number should have those values re-checked against the microscope. I cannot tell from the data which, if any, were."* (`RESEARCH_NOTEBOOK.md:6692–6694`).
- **Recurrence in the instrument driver — CORRECTED against the source card.** The review found the same defect class in `witec_ui_driver._parse_float`, which did `s.replace(',', '')` before `float()`, so a German-locale WITec Video Control rendering `66,09` µm became `6609.0` — a 1000× error into `z_start` and the Z safety window (`docs/planning/REVIEW_FINDINGS.md:24`). **This is now fixed in the tree**, and fixed with the *opposite* policy: a lone comma is treated as a decimal separator, because here the provenance *is* known (German vendor, small µm/step values, never thousands-grouped) — `src/raman/targeting/witec_ui_driver.py:494–520`, pinned by `src/raman/targeting/test_witec_ui_driver.py:17–28`. Draw it as one ANNOTATION line: same defect class, opposite correct answer, because one input has known provenance and the other does not.
- Entry date for the fix: **2026-07-10** (`RESEARCH_NOTEBOOK.md:6636`). Do not print the date inside the graphic (§7).

**Layout**

Single canvas, three stacked bands, strict top-to-bottom reading order. No panel letters — this is one argument, not three panels.

- **BAND A — the hazard table** (`x` 0.55–12.78 in, `y` 1.30–4.05 in; ≈ 52 % of the body). Four columns, six data rows plus a header row. Column x-edges: **Pasted text** 0.55–3.60 in · **Old parser returned** 3.60–5.70 in · **Coordinate error** 5.70–8.30 in · **Now** 8.30–12.78 in. Header row 0.34 in tall, data rows 0.38 in tall. Horizontal 1 px `RULE` hairlines between rows only; no vertical rules, no outer box. Row 2 (`8280,9`) is the emphasised row: `PANEL` fill across its full width plus a 3 px `PROBLEM` left-edge accent bar sticking 0.10 in into the left margin. All other rows sit on `PAPER`.
- **BAND B — the error-magnitude number line** (`x` 1.60–11.90 in, axis baseline at `y` 4.95 in; ≈ 26 % of the body). Single horizontal axis, **log₁₀ scale**, `|stage-coordinate error| (µm)`, domain **0.1 → 10,000**. Ticks and labels at exactly five decades: `0.1 · 1 · 10 · 100 · 1,000 · 10,000` (ANNOTATION, `INK-2`). No minor ticks, no gridlines, no axis box, spine on the bottom only. A **2 px solid `INK` vertical line at 5.0 µm** rises 0.55 in above the axis, capped by a label. Everything **left of 5.0 µm** is a `PROBLEM`-at-12 %-tint band running the full axis height, 0.30 in tall, labelled inside; everything **right** is a `NEUTRAL-1` band of the same geometry, labelled inside. Five markers sit **on** the axis: `0.9` (filled `PROBLEM` square, 0.16 in, in the tinted zone) and `1,000` · `1,272` · `3,197` · `8,272` (open `PROBLEM` squares, 0.13 in, 1.5 px stroke, in the neutral zone). The four right-hand markers are close together on log scale — label them once with a shared bracket, not four leader lines. A single 2 px `PROBLEM` dashed causality arrow drops from the emphasised table row's error cell (≈ x 6.10 in, y 4.05 in) to the filled 0.9 µm marker.
- **BAND C — fix + caveats** (`y` 5.55–6.45 in; ≈ 18 % of the body). One `FIX` badge (0.26 in filled rounded square, white `✓`, word `FIXED`) at x 0.55 in, followed by the fix rule at LABEL weight on one line, and beneath it two ANNOTATION lines in `INK-2`: the standing data caveat, prefixed by an **OPEN** badge (§6.9: `PANEL` fill, 1.5 px `PROBLEM` outline, `!`), and the driver-recurrence line. Both ANNOTATION lines are confined to `x` 0.55–9.30 in so they clear the locator inset.
- **LOCATOR INSET** — bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge 0.10 in above the takeaway strip. 18-segment rail; segment **S06** filled `SOFTWARE` `#46618C` with a 1 px `INK` outline; caption `S06 · REGISTER`. (Rail per F19/F20: BENCH S1–S5 · REGISTER S6–S9 · PLAN S10–S13 · ACQUIRE S14–S15 · RE-JOIN S16–S18 · MODEL S19–S20; S06 = Landmark fit.)

**Color & style application**

- `PROBLEM` `#C0392B` — the entire "Old parser returned" and "Coordinate error" columns (values, LABEL weight 500), the five axis markers, the silent-zone tint at 12 %, the emphasised row's accent bar, the dashed drop arrow, the OPEN caveat badge outline. This is the figure's dominant semantic colour, so the takeaway strip's 3 px left rule is `#C0392B`.
- `FIX` `#0F766E` — the "Now" column chips only, each a filled rounded chip with a white `✓` and one word in ANNOTATION caps: `✓ NORMALISED` (row 1) and `✓ REFUSED` (rows 2–6), each followed in `INK-2` by `→ landmark dropped` on rows 2–6. Plus the single `FIXED` badge in Band C. `FIX` appears nowhere else, so it never competes with `NUCLEUS` cyan (absent here).
- `INK` `#1F2937` — title, column headers, the 5.0 µm gate line and its label, the fix rule sentence. `INK-2` `#5B6572` — axis ticks, units, module paths, all footnotes, the section tag and figure ID.
- `RULE` `#C7CDD6` — row hairlines and the axis spine. `PANEL` `#F5F7FA` — the emphasised row fill. `NEUTRAL-1` `#DDE1E7` — the "caught" zone band.
- **Redundant encoding (mandatory):** caught-vs-silent is carried three ways — marker fill state (open = caught, filled = silent), position relative to the 5.0 µm line, and the words printed inside each zone. Nothing depends on hue.
- **Type:** all six pasted strings, both returned values and every module/constant name are **JetBrains Mono** at the surrounding step (LABEL 16 pt in the table, ANNOTATION 13 pt in footnotes). Everything else is Inter. Header row and the Band-C rule at HEAD/LABEL weight 600/500; no italics anywhere except the quoted rule sentence, which is set upright in quotation marks instead.
- **Motifs reused:** problem badge (§6.8) for the OPEN caveat; fix badge (§6.9); struck-out/forbidden-path styling is *not* used here (nothing is a path). No cell, laser-spot, spectrum or coverslip glyph appears — this figure is entirely in the problem/fix register.
- **Dark variant:** `PROBLEM` → `#E8695B`, `FIX` → `#31A79D`, `SOFTWARE` → `#7C9BC9`, base tokens to their `#12161B` / `#1B2129` / `#39414B` / `#EDEFF2` / `#A6AEB8` values. Marker shapes, tint percentages, dash pattern and layout identical.

**Annotations & callouts**

- Title: `The pasted minus sign that vanished — and why the 0.9 µm error was the dangerous one`
- Top-right: `F91` (mono, `INK-2`) above `PROBLEMS`
- Table header row: `Pasted into the landmark X / Y field` · `Old parser returned` · `Coordinate error (µm)` · `Now`
- Row parentheticals, ANNOTATION `INK-2`, under each pasted string: `U+2212 minus` · `decimal comma` · `digit grouping` · `digit grouping` · `scientific notation` · `two dots`
- Above the table, ANNOTATION mono, `INK-2`: `was: re.search(r"[-+]?\d+\.\d+", t) or re.search(r"[-+]?\d+", t) — ASCII only  ·  targeting_common.py :: _lm_num`
- Axis title: `Stage-coordinate error introduced by the paste (µm, log scale)`
- Gate label (above the 5.0 µm line, two lines): `5.0 µm` / `fit-RMS abort + held-out PRESS gate — landmark_max_rms_residual_um (configs/config.yaml:163)`
- Left zone label: `BELOW EVERY ALARM — absorbed by least squares, biases every exported target`
- Right zone label: `SELF-ANNOUNCING — the fit RMS explodes`
- Marker label (left): `0.9 µm  ·  8280,9 → 8280.0`
- Bracket label (right, over the four clustered markers): `1,000 · 1,272 · 3,197 · 8,272 µm`
- Drop-arrow label: `this is the dangerous one`
- Under the axis, ANNOTATION `INK-2`: `1.2.3 has no magnitude — it is not a number` and `In-sample RMS 3.814 µm passes ≤ 5.0 while the held-out residual is 10.0 µm (targeting_export.py:317)`
- Band C line 1 (LABEL, `INK`), after the `FIXED` badge: `Refuse, do not guess — "A missing landmark is visible; a wrong one is not."`
- Band C line 2 (ANNOTATION, `INK-2`), after the OPEN badge: `Standing caveat — sessions whose landmark coordinates were entered by pasting a negative number should be re-checked against the microscope. The data cannot say which.`
- Band C line 3 (ANNOTATION, `INK-2`): `Same defect class, opposite correct answer: witec_ui_driver._parse_float turned '66,09' µm into 6609.0 — now reads a lone comma as a decimal, because that input's locale IS known.`
- TAKEAWAY strip: `A tolerant parser mis-read six ordinary pastes — and the 0.9 µm error, not the 1,272 µm one, is the one no alarm could see.`

**Deliberately omitted**

- The `_lm_num` source body beyond the one old-regex line — §7 caps literal code at 3 lines and the regex is the only load-bearing text.
- The five still-parsed-unchanged cases (`13.78`, `P6 13.78`, `x -3.5 y`, `+7`, `5 then 3.14`) — they prove no regression but add six rows and no argument.
- The rejected `QDoubleValidator` alternative — a UI-mechanics aside that dilutes the parse-semantics point.
- Test names and the mutation-testing detail — verification belongs in the speaker notes, not the graphic.
- A legend — four columns and two zone labels are directly labelled, so a key would only restate them.
- Any cell, laser-spot or coverslip glyph — the physical register never enters this figure.

**Data / assets needed**

None — fully vector and fully schematic; there is no plot to export and no screenshot to take. Every string, value, constant and quotation is already verified in the repo: `RESEARCH_NOTEBOOK.md:6636–6694`, `src/raman/targeting/targeting_common.py:60–118`, `src/raman/targeting/targeting_registration.py:78–82`, `src/raman/targeting/targeting_export.py:307–330`, `src/raman/targeting/witec_ui_driver.py:494–520`, `src/raman/targeting/test_targeting_window_helpers.py:81–111`, `configs/config.yaml:163`, `docs/planning/REVIEW_FINDINGS.md:24`. The designer must reproduce the Unicode characters literally — U+2212 MINUS SIGN in `−636.1` must survive the font pipeline and must be visibly different from the ASCII hyphen in the "Now" column; if the chosen mono face renders them identically, add the ANNOTATION parenthetical `U+2212` (already specified) and do not substitute a lookalike. Nothing here requires a `[PLACEHOLDER — presenter to supply]` mark.

**Prompt for a graphics AI**

Flat 13.333 × 7.5 in white `#FFFFFF` slide, Inter, no shadows or icons. Title top-left 28 pt: "The pasted minus sign that vanished — and why the 0.9 µm error was the dangerous one"; `F91` / `PROBLEMS` top-right in grey `#5B6572`. Upper half: a six-row table, 1 px `#C7CDD6` horizontal hairlines only, columns "Pasted into the landmark X / Y field", "Old parser returned", "Coordinate error (µm)", "Now". Monospace rows: `−636.1`→`636.1`→1,272 µm; `8280,9`→`8280.0`→0.9 µm; `1,234.5`→`234.5`→1,000 µm; `8,280`→`8.0`→8,272 µm; `3.2e3`→`3.2`→3,197 µm; `1.2.3`→`1.2`→not a number. Old values and errors crimson `#C0392B`; "Now" holds teal `#0F766E` chips with a white ✓ — `✓ NORMALISED` on row 1, `✓ REFUSED` on rows 2–6. Fill the `8280,9` row `#F5F7FA` with a 3 px crimson left bar. Beneath, one log axis "Stage-coordinate error introduced by the paste (µm, log scale)", decade ticks 0.1–10,000, a 2 px black line at 5.0 µm labelled "fit-RMS abort"; tint left of it crimson 12 % labelled "BELOW EVERY ALARM", right `#DDE1E7` labelled "SELF-ANNOUNCING". One filled crimson square at 0.9, four open ones at 1,000 / 1,272 / 3,197 / 8,272, and a dashed crimson arrow from the highlighted row to the filled square labelled "this is the dangerous one". Bottom: a teal ✓ badge reading 'Refuse, do not guess — "A missing landmark is visible; a wrong one is not."', two small grey caveat lines, and a crimson rule under the closing sentence.

---

### F92 — The curved-to-flat focus regression: what a 3-parameter plane cost, in micrometres

**Section:** Problems · **Priority:** core · **Type:** three-panel: LOOCV RMS bars (plane vs spline), plane-minus-spline difference map across the field, and a safe/at-risk consequence ledger

**Why this figure exists**

The audience has just been told the platform plans acquisitions on a fitted focus surface, and the obvious question is "how do you know that surface is right?" This figure answers it with the project's sharpest self-audit: a commit that bundled a genuine coordinate-frame fix with a silent model downgrade — thin-plate spline replaced by a flat tilted plane `z = a·x + b·y + c` — and was caught only because the operator said his focal bands looked "more straight" than he remembered. Without it the talk has no answer to "what happens when your own tooling regresses and every test stays green," and the 1,406-test suite staying green through the regression is exactly the kind of thing a reviewer will probe. It also draws the line the deck depends on: collected spectra were never at risk, because collection focus was set live at the instrument; what was at risk was every future export. Finally, it demonstrates the decision rule the project actually uses — held-out error against a physical constraint (depth of field), not an in-sample fit statistic.

**The one takeaway**

*Swapping the thin-plate spline for a flat plane nearly doubled held-out focus error (0.92 → 1.54 µm) and missed by up to 3.7 µm at the field edges — past the objective's depth of field — so future acquisitions would have been planned out of focus.*

**What it must show**

Panel A — held-out (leave-one-out) RMS on the SAME 40 real landmarks, one well (`Save_Session_21`, well HDF7_2D_26):

- Flat tilted plane, 3 parameters: **1.54 µm** — `RESEARCH_NOTEBOOK.md:1785`, `:3394`
- Thin-plate spline, interpolating, SHIPPED: **0.92 µm** — `RESEARCH_NOTEBOOK.md:1785`, `:1765`, `:3394`
- Degree-2 quadratic, cross-validated best but REJECTED: **0.80 µm** — `RESEARCH_NOTEBOOK.md:1752`, `:1818`
- Objective depth-of-field reference band, **≈ 1–2 µm** — `RESEARCH_NOTEBOOK.md:1789`. Objective is `Zeiss EC Epiplan-Neofluar Dic 20x / 0.5` (`configs/config.yaml:22`). *The 1–2 µm figure is stated in the notebook, not measured here — label it as stated.*
- Why the best LOOCV lost: the spline reproduced the 2026-07-05 collection's per-band cell counts `323/283/360/345/385/353` against the plan's `323/283/361/345/385/354` — **2 cells of 2,051** — while the quadratic drifted **~345 cells (17 %)** into adjacent bands (`RESEARCH_NOTEBOOK.md:1754-1757`).

Panel B — plane-minus-spline predicted focus Z across the bright-field field:

- Peak disagreement **3.7 µm ≈ 0.9 of a 4.0 µm band**, at the field edges (`RESEARCH_NOTEBOOK.md:1787`)
- Worst-case interior cells would be planned **~4 µm off** in Z (`RESEARCH_NOTEBOOK.md:1788-1789`)
- The 40 landmarks and the fit's convex hull (outside it the surface extrapolates and a cell is never banded or exported — `height_map.py:135-144`, `RESEARCH_NOTEBOOK.md:1833-1837`)
- Field extent in bright-field pixels: **[PLACEHOLDER — presenter to supply]** (regenerate; see Data/assets)

Panel C — the consequence ledger, SAFE vs AT RISK:

- SAFE — no already-collected spectrum touched: collection focus was set live at the instrument (`RESEARCH_NOTEBOOK.md:1814-1816`, `:1769-1770`)
- SAFE — exported point count `23,468` and band spacing `4.0 µm` unchanged; no pixel-frame coordinate moved (`RESEARCH_NOTEBOOK.md:3390-3391`)
- AT RISK — every one of the **20** exported focal-band Z values moved **+2.10 µm**, uniformly (`RESEARCH_NOTEBOOK.md:3387-3389`). *Honest caveat to carry in the caption: this diff was measured as the bundled Phase-2 change (frame + model), not the model swap alone.*
- AT RISK — cells redistributed between bands: band 00 `441 → 658` points, band 13 `1667 → 1384`, band 19 `176 → 47` — the surface's shape changed, not just its offset (`RESEARCH_NOTEBOOK.md:3392-3393`)
- AT RISK — reopened band display and all future export focus planning; only the flag and the landmarks are persisted, never the surface, so every reopened pre-7/16 well is re-fit with today's model (`RESEARCH_NOTEBOOK.md:1780-1782`)

Cross-cutting facts that must appear somewhere:

- Plane residuals are spatially **clustered, permutation p = 0.0005** — real structure, not autofocus noise (`RESEARCH_NOTEBOOK.md:1786`)
- Regression commit `e59252b` (2026-07-16); the bundled stage→BF-pixel frame change was a genuine fix and was **kept** (`RESEARCH_NOTEBOOK.md:1778-1780`, `:1810-1812`)
- Shipped model today: `scipy.interpolate.RBFInterpolator`, `kernel="thin_plate_spline"`, `smoothing=1.0`, all landmarks, requiring `_TPS_MIN_POINTS = 10`; sparser re-visits fall back to an offset+tilt plane (`src/raman/imaging/height_map.py:34-35, 112-123`)
- Post-fix gate: warn if LOO RMS > `focus_surface_rms_warn_um: 2.0` **or** worst single landmark LOO residual > `focus_surface_worst_warn_um: 4.0` (`configs/config.yaml:161-162`) — gating on RMS alone would dilute a +8 µm typo across 40 landmarks to RMS ≈ 1.9 µm and pass green (`RESEARCH_NOTEBOOK.md:1716-1718`)
- Process finding: the unit suite was green throughout (**1,406 tests**) because no unit test pins the end-to-end focal Z of a real session; only the opt-in GUI golden (`RAMAN_GUI_GOLDEN=1`) caught it, a day late (`RESEARCH_NOTEBOOK.md:3411-3415`)

**Layout**

Canvas 13.333 × 7.5 in. Title band at top-left, `The curved-to-flat focus regression: what a 3-parameter plane cost, in micrometres`, one line, TITLE 28 pt. Right margin, same baseline: `PROBLEMS` in ANNOTATION caps, `INK-2`; `F92` in ANNOTATION mono directly above it. Body occupies y = 1.30 in to 6.55 in. Takeaway strip from y = 6.65 in, height 0.45 in.

Three panels, 4 + 4 + 4 columns, each ≈ 3.94 in wide, separated by the 0.22 in column gutter. Reading order strictly A → B → C, left to right. Panel letters `A`, `B`, `C` at HEAD 20 pt, weight 600, `INK`, outside each panel's top-left corner, offset 0.10 in left and 0.02 in up. Panel fill `PANEL`, 1 px `RULE` border, 0.18 in inner padding. Panels A and B run the full body height; **panel C stops at y = 5.95 in** so the mandatory locator inset clears it.

**Panel A (≈ 30 % of body area) — held-out error, three models.** Vertical bar chart, three bars, equal width 0.55 in, gap 0.30 in, left-to-right in the order the story happened: `Plane (3 params)` · `Quadratic (deg 2)` · `Spline (thin-plate)`. Y axis `Held-out (leave-one-out) RMS focus error (µm)`, range 0 to 2.0, ticks at 0, 0.5, 1.0, 1.5, 2.0, no top or right spine, no gridlines. Bar heights 1.54, 0.80, 0.92. Each bar carries its value in LABEL weight 500 directly above it: `1.54`, `0.80`, `0.92`. Behind the bars, a horizontal reference ribbon spanning 1.0–2.0 on the y axis, labelled inside at ANNOTATION. X-axis category labels below each bar at LABEL, two lines each — model name on line 1, parameter count / status on line 2. Sub-caption inside the panel foot, ANNOTATION, `INK-2`: `Same 40 landmarks, one well (Save_Session_21). Leave-one-out, not in-sample.`

**Panel B (≈ 35 %) — the difference map.** A square raster map (≈ 2.9 × 2.9 in) of `plane − spline` predicted focus Z evaluated on a regular grid over the bright-field field. Diverging ramp, **symmetric limits ±3.7 µm, zero pinned to the neutral midpoint**. Axes `Bright-field x (px)` and `Bright-field y (px)`; min and max tick values `[PLACEHOLDER — presenter to supply]`, at most 3 ticks per axis. The 40 landmarks overplotted as 1 px `INK` open rings, ≈ 0.06 in diameter, direct-labelled once: `40 focus landmarks`. The fit's convex hull as a dashed 1.5 px `INK-2` outline, labelled `Surface hull — outside it: no band, no export`. One leader line from the largest-magnitude edge region to a two-line callout. Horizontal colourbar beneath the map, 2.6 × 0.16 in, with `−3.7`, `0`, `+3.7` ticks and the label `Plane − spline predicted focus Z (µm)`.

**Panel C (≈ 25 %) — the ledger.** Two stacked blocks, no borders of their own, separated by 0.26 in. Each block: a 4 px full-height left accent bar, a HEAD-size header row, then 2–3 rows of LABEL text with a hanging badge. Top block header `SAFE — already collected`; bottom block header `AT RISK — future planning`. Rows are single lines, hairline `RULE` separators, no cell fills. Numbers inside rows set at LABEL weight 500; the rest at 400.

Bottom-right, the mandatory 18-segment locator rail, 2.60 × 0.52 in, right edge on the right margin, bottom edge 0.10 in above the takeaway strip. Active run = segments 11–12 (`S11 Focal Z-bands`, `S12 Export CSV` on the F19 canonical rail), filled `SOFTWARE` with a 1 px `INK` outline; the rest `NEUTRAL-1`. Caption beneath in ANNOTATION: `S11–S12 · PLAN`.

**Color & style application**

Deuteranopia rule §3 names this figure explicitly: green and crimson may never be the two arms of one contrast here, so **no data mark is crimson and no data mark is green**. All three bars use the non-semantic `NEUTRAL` ladder plus fill state:

- Plane bar → `NEUTRAL-4` `#6B7480` solid (darkest = worst held-out error)
- Spline bar → `NEUTRAL-2` `#BFC6CF` solid (shipped)
- Quadratic bar → **no fill**, 1.5 px `NEUTRAL-3` `#98A1AC` outline (open = considered and rejected; fill state is the redundant encoding, so the lightness rule on same-shape fills is satisfied by the plane/spline pair alone at ≈ 30 L* apart)
- Depth-of-field ribbon → `NEUTRAL-1` `#DDE1E7` fill, dashed 1 px `RULE` `#C7CDD6` top and bottom edges

Crimson `PROBLEM` `#C0392B` appears **only as badges and accent bars**: the problem badge over the plane bar (motif §6.8 — 0.26 in filled rounded square, white `!`), and the AT RISK block's 4 px left accent bar in panel C. Teal `FIX` `#0F766E` appears **only as a chip** (motif §6.9 — white `✓` + word) beside the spline bar and as the SAFE block's left accent bar. Neither hue ever fills a bar or a map cell.

Panel B uses the licensed diverging colormap **vik (Crameri)**, `RdBu_r` as the fallback, symmetric about zero with the zero tick explicitly labelled — the only gradient permitted anywhere on the slide because it encodes a real signed continuous variable.

Type: Inter throughout; `height_map.py`, `RBFInterpolator`, `kernel="thin_plate_spline"`, `e59252b`, `focus_surface_rms_warn_um`, `RAMAN_GUI_GOLDEN=1` and `Save_Session_21` set in **JetBrains Mono** at the surrounding step's size. `INK` `#1F2937` for type and axes, `INK-2` `#5B6572` for annotation, units and the hull outline. Panels `PANEL` `#F5F7FA` on `PAPER` `#FFFFFF`, hairlines `RULE` `#C7CDD6`. Locator rail active segments `SOFTWARE` `#46618C`. Takeaway strip left rule 3 px in `PROBLEM` `#C0392B`. Motifs reused: problem badge (§6.8), fix badge (§6.9), locator rail (§5). No coverslip cross-section, no cell glyphs, no laser spots — none are load-bearing here.

Dark variant: swap base and semantic tokens to their dark-column values; the vik map is unchanged and gains a 1 px `RULE` border.

**Annotations & callouts**

- Title: `The curved-to-flat focus regression: what a 3-parameter plane cost, in micrometres`
- Section tag / ID: `PROBLEMS` · `F92`
- Panel A head: `A  Held-out error, same 40 landmarks`
- Bar categories: `Plane\n3 params — 2026-07-16` · `Quadratic\ndeg 2 — rejected` · `Spline\nthin-plate — shipped`
- Bar values: `1.54` · `0.80` · `0.92`
- Problem badge over the plane bar: `! 1.7× worse held out`
- Fix chip beside the spline bar: `✓ RESTORED`
- Ribbon label: `Objective depth of field ≈ 1–2 µm (stated, not measured)`
- Panel A note, ANNOTATION: `Best LOOCV lost: the spline reproduced the collection's per-band counts to 2 cells in 2,051; the quadratic drifted ~345 (17 %).`
- Panel A foot: `Leave-one-out on the same 40 landmarks. Same well, same data, different model.`
- Panel B head: `B  Plane − spline, across the field`
- Panel B callout: `Up to 3.7 µm at the edges\n≈ 0.9 of a 4.0 µm band`
- Panel B secondary label: `Residuals spatially clustered — permutation p = 0.0005`
- Panel B hull label: `Surface hull — outside it: no band, no export`
- Panel B axes: `Bright-field x (px)` · `Bright-field y (px)` · ticks `[PLACEHOLDER — presenter to supply]`
- Colourbar: `Plane − spline predicted focus Z (µm)`, ticks `−3.7` `0` `+3.7`
- Panel C head: `C  What it cost`
- SAFE block: header `SAFE — already collected`; rows `Every collected spectrum — focus was set live at the instrument` · `23,468 exported points, 4.0 µm band spacing — unchanged` · `No pixel-frame coordinate moved`
- AT RISK block: header `AT RISK — future planning`; rows `All 20 exported band Z values shifted +2.10 µm` · `Band membership moved: band 00 441→658, band 13 1667→1384, band 19 176→47` · `Every future export planned up to ~4 µm out of focus`
- Panel C foot, ANNOTATION `INK-2`: `+2.10 µm measured as the bundled Phase-2 diff (frame + model), not the model swap alone. Commit e59252b; the frame fix was kept.`
- Locator caption: `S11–S12 · PLAN`
- Takeaway strip: `A flat plane nearly doubled held-out focus error and missed by 3.7 µm at the edges — collected spectra were safe, future acquisitions would not have been.`

**Deliberately omitted**

- The quadratic's 4.7 µm bend from the plane — a third model's geometry, and panel B already carries one magnitude.
- The z0 values (0.45 spline / 0.43 quadratic / 0.5 collection / 2.6 plane) — they belong to the sibling band-renumbering figure, not here.
- The `focus_surface_rms_warn_um` / `focus_surface_worst_warn_um` gate and the +8 µm-typo dilution argument — the guard is its own figure; mention it in speaker notes.
- The stage→BF-pixel frame change — a genuine fix in the same commit, worth one clause in panel C's foot but not a panel.
- The 1,406-green-tests process finding — a strong line to *say*, not a fourth panel.
- Any napari screenshot of the wavy-vs-straight bands — the operator's visual complaint is the trigger, not the evidence.

**Data / assets needed**

- **Panel A: nothing to regenerate.** All four numbers are verified in `RESEARCH_NOTEBOOK.md` (lines 1752, 1765, 1785, 1789, 1818, 3394).
- **Panel B must be regenerated — no such asset exists in the repo** (`docs/audit/` holds only the nucleus-mask PNG, and neither `tools/render_bands.py` nor `tools/capture_focus.py` produces a focus-difference map). Reproduce it from the 40 `(pixel, z)` landmarks of the real session with both code paths already in `src/raman/imaging/height_map.py`: the spline via `HeightMap.fit_pixel_frame` (takes the TPS branch at ≥ 10 landmarks, line 112) and the plane via the `_plane_design` least-squares branch (lines 38-40, 120), then evaluate both with `predict_pixel` on a regular grid over the bright-field extent and difference them. Mask or fade everything outside `needs_refocus` (line 135).
- **Source session:** `Save_Session_21_Date_7_7_26.zip`, well `HDF7_2D_26` — **not in git** (the repo backs up source only), so the presenter must supply it from local storage.
- **Bright-field field extent in pixels** for panel B's axis ticks: **[PLACEHOLDER — presenter to supply]** from the session's `labels.npz` shape.
- **Sign of the peak difference** (whether the plane sits above or below the spline at the edge): **[PLACEHOLDER — presenter to supply]** from the regenerated map; the notebook records only the magnitude, 3.7 µm.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in light slide, white `#FFFFFF`, Inter type, no shadows, no 3D, nothing under 13 pt. Title top-left: "The curved-to-flat focus regression: what a 3-parameter plane cost, in micrometres"; "F92" and "PROBLEMS" top-right in grey `#5B6572`. Three equal panels filled `#F5F7FA` with 1 px `#C7CDD6` borders, lettered A, B, C outside their top-left corners. Panel A: three vertical bars titled "Plane 3 params", "Quadratic deg 2 rejected", "Spline thin-plate shipped" at heights 1.54, 0.80, 0.92 on a y axis "Held-out (leave-one-out) RMS focus error (µm)" ticked 0–2.0; plane bar solid `#6B7480`, spline solid `#BFC6CF`, quadratic unfilled with a `#98A1AC` outline; a pale `#DDE1E7` band spans 1.0–2.0 labelled "Objective depth of field ≈ 1–2 µm". A small crimson `#C0392B` rounded badge with a white "!" reads "1.7× worse held out"; a teal `#0F766E` chip with a white "✓" reads "RESTORED". Panel B: a square diverging vik (or RdBu_r) heatmap of "Plane − spline predicted focus Z (µm)", symmetric ±3.7 with zero at the neutral midpoint, 40 small dark open rings for landmarks, a dashed hull outline, a horizontal colourbar ticked −3.7 / 0 / +3.7, and a callout "Up to 3.7 µm at the edges ≈ 0.9 of a 4.0 µm band". Panel C: two ledger blocks with 4 px left bars — teal "SAFE — already collected", crimson "AT RISK — future planning" — three short rows each. Bottom-right: an 18-segment grey rail with segments 11–12 filled `#46618C`, captioned "S11–S12 · PLAN". Bottom strip: a 3 px `#C0392B` rule and the takeaway in `#1F2937`.

---

### F93 — A band index is not a physical band: excluding one cell renumbered every focal band

**Section:** Problems · **Priority:** core · **Type:** before/after Z-axis strip: two bin grids offset by the z0 shift over fixed cell Z values, beside the replacement measured-cell rule

**Why this figure exists**
Acquisition on this platform is split into fixed-Z focal bands so that every cell in a band is within ±2 µm of the objective's focus when the laser fires. The audience's question, once they see a band list that says "remaining" over cells that were visibly already measured, is *"so was the data collected out of focus, or is the software lying?"* — and the answer has to be unambiguous, because a focus error would invalidate spectra while a bookkeeping error would not. This figure answers it by showing that the cells and the focus surface never moved; only the integer used to name a Z-slice moved. It is also the deck's cleanest general lesson for a non-specialist: a derived key drifted out from under stored data, and the fix was to key status to something that cannot drift. Without it, the "no spectrum was affected" claim in the talk sounds like a defence rather than a demonstration.

**The one takeaway**
*A band index is not a band: a z₀ shift renumbered them, stranding 784 measured cells.*

**What it must show**

- **The rule that defines a band index:** `band index = floor((predicted_Z − z₀) / (2 · tolerance))`, with `z₀ = the minimum predicted Z over the currently gated cell set`. Verified: `src/raman/imaging/focal_bands.py:83–85` (`z0, z1 = zu.min(), zu.max()`; `b = np.floor((zu - z0) / width)`), band width = `2.0 * tol` at line 74, set-Z = bin centre at line 91.
- **This well's geometry:** tolerance ±2 µm → band width **4 µm**; bins `#00`–`#15`, six of them collected (`#04, #09, #11, #12, #13, #15`). Verified: `RESEARCH_NOTEBOOK.md:1848` (`floor((predicted_Z − z0) / 4 µm)`), `:1904` ("isolated at 4/9/15 and contiguous at 11–12–13").
- **The two z₀ values:** collection 5 Jul `z₀ = 0.5 µm`; reopened save 7 Jul `z₀ = 2.645 µm` (full recomputed value 2.6451779387…). Shift = **+2.145 µm**, ≈ half a 4 µm band. Verified: `RESEARCH_NOTEBOOK.md:1851`, `:2002`.
- **The cause:** a few low cells were excluded/gated, so the *minimum* predicted Z of the gated set rose. Verified: `RESEARCH_NOTEBOOK.md:1851–1852`. The exact number of excluded cells is **not** in the record → label it `n = [PLACEHOLDER — presenter to supply]`.
- **The consequence, with real numbers:** 38 % of the 2051 measured cells fell into bands not marked collected; bands `#03 / #08 / #10 / #14` held **784 measured cells** while the list showed "remaining"; bands `#11 / #12` were 100 % aligned. Verified: `RESEARCH_NOTEBOOK.md:2000`, `:2032–2034`.
- **The exoneration, stated first:** the focus surface never moved — 40 landmarks + Z and the recomputed z₀ are byte-identical across all ten incremental saves (13→22), so every cell's predicted Z is fixed and the band plan reproduces exactly. Verified: `RESEARCH_NOTEBOOK.md:1849–1850`, `:2001–2003`.
- **The defective write:** `_load_band_result` recorded `measured_ids` = every cell in the result file, but `bands_collected` = only the **mode** band index. Verified: `src/raman/targeting/targeting_acquisition.py:2079–2083` calling `focal_bands.identify_collected_band()` (`focal_bands.py:255–266`, "band = the MODE band index over matched cells").
- **Why the guard was silent:** `_band_plan_sig` hashes only `(z0, width, n_bins)` and is reset to `None` on load, which skips the clear branch — the `band_audit` trail was empty. Verified: `targeting_acquisition.py:563–568` and `targeting_session.py:621`.
- **Fix 1 (structural):** `focal_bands.band_collection_status(band_cells, measured_ids) → {band_idx: (n_measured, n_total)}` — `focal_bands.py:161–179`, consumed at `targeting_acquisition.py:1844`. The list now renders `✓ complete` / `◐ N/M cells measured` / `exported` / `remaining` from cells, never from a stored index (`targeting_acquisition.py:1852–1862`).
- **Fix 2 (provenance as data):** `cell_collect_z[cell_id] = band.set_z_um` written at export — `targeting_acquisition.py:1641`; persisted JSON-native `{str(id): float(z)}` at `targeting_session.py:228–229`.
- **The post-fix band list, quoted:** band 3 = `◐ 140/396`, band 4 = `◐ 183/345`, bands 11/12 = `✓ complete`, no measured cells stranded. Verified: `RESEARCH_NOTEBOOK.md:2036–2038`. Real row format is `#{index:02d}  z {set_z:+.1f} µm  {n} cells  —  {marker}` (`targeting_acquisition.py:1874–1875`). The set-Z values `+16.6` and `+20.6 µm` shown on those rows are **computed** from the verified `z₀ = 2.645 µm` and 4 µm width (`z₀ + (i+0.5)·4`), not quoted; they are corroborated by the repo's own fixtures (`test_focal_band_completion.py` uses `cell_collect_z = {7: 20.6, 12: 16.6}`).
- **The safety statement:** no spectral data affected — each band's cells were exported and measured at that band's set-Z *as defined at export time*, and a band's cells are within ±2 µm of their own set-Z by construction. Verified: `RESEARCH_NOTEBOOK.md:2012–2014`, `focal_bands.py:5–7`.
- **Panel A honesty marker:** the individual cell dot positions are illustrative, so panel A carries `SCHEMATIC — NOT MEASURED`. The bin edges and both z₀ values in it are real.

**Layout**

Canvas 13.333 × 7.5 in. Title band, body, takeaway strip per the system. **Two panels, 7 + 5 split.**

- **Title band (y 0.45–1.20):** title at the left margin, one line, 28 pt; `PROBLEMS` right-aligned at the right margin on the same baseline; `F93` in ANNOTATION mono above it. If the title exceeds the 12.23 in live width, tighten tracking to −10/1000 — do not shrink the type.
- **Panel A (x 0.55 → 7.61 in, y 1.30 → 5.93 in; ~55 % of the body).** Panel label `A` outside at (0.45, 1.28). Inside, top-down:
  1. HEAD line: `Same cells, same focus surface — two numberings`.
  2. **Upper bin grid** (y 1.95–2.50): five abutting rectangles, edges at Z = 0.5, 4.5, 8.5, 12.5, 16.5, 20.5 µm, labelled `#00 #01 #02 #03 #04` in ANNOTATION at each bin's centre. Bin `#04` is the collected one — filled one value darker, with `set-Z +18.5 µm` beneath it. Caption above the row, LABEL: `Collection grid — 5 Jul · z₀ = 0.5 µm`.
  3. **Cell strip + axis** (y 2.60–3.35): cells drawn as 0.055 in marks at their fixed predicted Z, jittered vertically inside the strip. Filled `INK` disks = measured; open `NEUTRAL-3` rings = candidate, not measured; three `EXCLUDED` hatched-✕ marks at Z ≈ 0.5–2.6 µm. Axis line at y = 3.35, title `Predicted focal Z (µm)`, ticks at 0, 4, 8, 12, 16, 20 (ANNOTATION), no gridlines.
  4. **Lower bin grid** (y 3.50–4.05): five rectangles, edges at Z = 2.645, 6.645, 10.645, 14.645, 18.645, 22.645 µm, labelled `#00`–`#04`. Bins `#03` and `#04` outlined 1.5 px `PROBLEM`, each tagged `"remaining"`. Caption beneath, LABEL: `Reopen grid — 7 Jul · z₀ = 2.645 µm`.
  5. **The shift**: a 2 px `PROBLEM` arrow from Z = 0.5 to Z = 2.645 sitting between the strip and the lower grid at the far left, labelled `z₀ +2.145 µm (≈ ½ of the 4 µm band)`.
  6. **The smear**: two dashed `RULE` drop lines from the upper grid's `#04` edges (Z = 16.5 and 20.5) straight down through the cell strip into the lower grid, plus a `PROBLEM` brace under the lower grid spanning bins `#03`–`#04`: `one collected band → two current bins`.
  7. Bottom-left of the panel, ANNOTATION `INK-2`: `SCHEMATIC — NOT MEASURED · bin edges from the real z₀ values; individual cell positions illustrative`.
- **Panel B (x 7.91 → 12.78 in, y 1.30 → 5.93 in; ~38 % of the body).** Panel label `B` outside at (7.81, 1.28). Vertical stack, three blocks separated by 1 px `RULE` hairlines:
  1. **Before block** — `PROBLEM` badge + `Completion keyed to a stored index`; one mono line struck through 2 px `PROBLEM`; a two-line consequence ledger; then a hairline and the exoneration line.
  2. **After block** — `FIX` badge (`✓ FIXED`) + `Completion derived from the cells`; two mono lines; then the post-fix band-list rows in a `PANEL`-fill box with a 1 px `RULE` border, mono, rendered exactly as the app renders them.
  3. **Safety chip** at the panel's bottom: a `FIX`-filled rounded chip `✓ NO SPECTRUM AFFECTED` with one ANNOTATION line beneath.
- **Locator inset:** bottom-right, x 10.18–12.78, y 6.03–6.55, per §5. Active segments = the PLAN → ACQUIRE stages that F19 assigns to focal-band planning and per-band export. Caption `S__–S__ · PLAN → ACQUIRE` — copy the stage numbers from the F19 master rail; do not guess them.
- **Takeaway strip:** y 6.65–7.10, 3 px `PROBLEM` left rule, one sentence, HEAD 600, `INK`.
- **Reading order:** A's upper grid → cell strip → lower grid (the eye travels down through the same fixed cells and sees the numbers change), then across to B, top to bottom.

**Color & style application**

- `PAPER` `#FFFFFF` canvas; `PANEL` `#F5F7FA` panel fills with 1 px `RULE` `#C7CDD6` borders.
- `NEUTRAL-1` `#DDE1E7` = uncollected bins in both grids; `NEUTRAL-2` `#BFC6CF` = the one collected bin (`#04`, upper grid). Value ladder only — the grids carry no hue.
- `MEASURED` / `INK` `#1F2937` filled disk = a measured cell; `NEUTRAL-3` `#98A1AC` open ring = a candidate cell not yet measured. Fill state is the encoding, not colour.
- `EXCLUDED` `#98A1AC` + 45° hatch + `✕` = the low cells whose exclusion lifted z₀. This is the causal object in the figure and uses the deck's standard excluded encoding.
- `PROBLEM` `#C0392B` = the z₀-shift arrow, the two mis-numbered bins' outlines, the `"remaining"` tags, the smear brace, the `!` badge, the strike-through, and the takeaway's left rule.
- `FIX` `#0F766E` = the `✓ FIXED` badge, the two fix mono lines' accent, and the `✓ NO SPECTRUM AFFECTED` chip.
- `INK-2` `#5B6572` = captions, units, module provenance lines, the `SCHEMATIC — NOT MEASURED` note, and the `[PLACEHOLDER — presenter to supply]` string.
- **Motifs reused:** problem badge (§6.8) and fix badge (§6.9) — same geometry, separated by a full block and distinguished by glyph (`!` vs `✓`) and word, which is the deck's required redundant encoding for the `PROBLEM`/`FIX` L* pair (46 vs 43); dataflow/causality arrow conventions (§6.7) for the z₀ arrow; architecture-style hairline block separators in panel B.
- **No `RAMAN-532`, no `FL1`/`FL2`, no `CELL-EDGE`, no `NUCLEUS`, no `SIG`.** No spectrum, no image, no cell glyph is drawn, so the reserved physical hues stay out and the green-vs-crimson deuteranopia pair never co-occurs. Grayscale-safe: every distinction is value + fill state + shape + a direct label.
- Type: Inter throughout; JetBrains Mono at the same pt size for the five machine strings (function names, keys, list rows).

**Annotations & callouts**

Panel A
- Heading: `Same cells, same focus surface — two numberings`
- `Collection grid — 5 Jul · z₀ = 0.5 µm`
- Bin labels: `#00` `#01` `#02` `#03` `#04`; under the collected bin: `set-Z +18.5 µm`
- Axis: `Predicted focal Z (µm)`; ticks `0` `4` `8` `12` `16` `20`
- Near the hatched marks: `a few low cells excluded (n = [PLACEHOLDER — presenter to supply]) → new minimum`
- Shift arrow: `z₀ +2.145 µm (≈ ½ of the 4 µm band)`
- `Reopen grid — 7 Jul · z₀ = 2.645 µm`
- Tags on the two outlined bins: `"remaining"`
- Brace: `one collected band → two current bins`
- Footnote: `SCHEMATIC — NOT MEASURED · bin edges from the real z₀ values; individual cell positions illustrative`

Panel B
- `!` badge: `Completion keyed to a stored index`
- Mono, struck through: `bands_collected.add(mode_band_index)`
- Provenance, ANNOTATION: `targeting_acquisition.py · identify_collected_band()`
- Ledger: `784 of 2051 measured cells (38 %) sat in bands shown "remaining"`
- Ledger: `bands #03 · #08 · #10 · #14 mislabelled — bands #11 · #12 100 % aligned`
- Ledger: `guard was silent: _band_plan_sig hashes only (z₀, width, n_bins) and is None on load`
- Exoneration line: `Ruled out first — the focus surface never moved: 40 landmarks byte-identical across all ten saves`
- `✓ FIXED` badge: `Completion derived from the cells`
- Mono: `band_collection_status(band_cells, measured_ids) → {band: (n_measured, n_total)}`
- Mono: `cell_collect_z[cell_id] = band.set_z_um   # at export`
- Provenance, ANNOTATION: `focal_bands.py:161 · targeting_acquisition.py:1641`
- Band-list box header, ANNOTATION: `After the fix, same session:`
- Mono rows: `#03  z +16.6 µm  396 cells  —  ◐ 140/396 cells measured`
- Mono rows: `#04  z +20.6 µm  345 cells  —  ◐ 183/345 cells measured`
- Mono row: `#11, #12  —  ✓ complete`
- Chip: `✓ NO SPECTRUM AFFECTED`
- Under the chip: `every cell was measured at its band's set-Z as defined at export time — within ±2 µm by construction`

Takeaway strip
- `A band index is not a band: a z₀ shift renumbered them, stranding 784 measured cells.`

**Deliberately omitted**

- The full 0–64 µm Z span and all sixteen bins — a 0–22 µm window puts cause (excluded cells at z ≈ 0.5–2.6) and effect (one band straddling two bins) in one frame.
- The `_load_band_result` / mode-band code path drawn as a flow diagram — one struck-out line names it; the mechanism is not the takeaway.
- The 2026-07-19 legacy reconstruction from incremental save diffs (six bands recovered, `RECONSTRUCTED` marker) — that is a follow-on repair and its own figure.
- The multi-round generalisation (`cell_round` + `cell_collect_z`, `_reset_band_lifecycle`) — belongs with the re-acquisition figures.
- Any spectrum, cell image, or fluorescence overlay — nothing here is about signal, and drawing one would invite the very confusion the figure removes.

**Data / assets needed**

Fully schematic in geometry; every quantity is quoted or derived from the repo. Presenter must supply only:
1. `n` = how many low cells were excluded — not in `RESEARCH_NOTEBOOK.md` or the code; currently `[PLACEHOLDER — presenter to supply]`.
2. The two stage numbers for the locator inset, copied from the F19 master rail.
3. *Optional confirmation asset:* a screenshot of the post-fix Focal Z-Banding list for `Save_Session_21` (well `HDF7_2D_26`) from the real app, to confirm the two quoted `◐` rows and the `+16.6 / +20.6 µm` set-Z values rendered by `src/raman/targeting/targeting_acquisition.py:1874`.

Source files behind the figure: `C:\Code\Single Cell Area Scan Raman & Fluorescence Overlay Project\src\raman\imaging\focal_bands.py`, `…\src\raman\targeting\targeting_acquisition.py`, `…\src\raman\targeting\targeting_session.py`, `…\RESEARCH_NOTEBOOK.md` (entries dated 2026-07-18 and 2026-07-19).

**Prompt for a graphics AI**

Flat 13.333 × 7.5 in slide, white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left 28 pt `#1F2937`: "A band index is not a physical band: excluding one cell renumbered every focal band"; `PROBLEMS` and `F93` right-aligned in `#5B6572`. Left panel (7.06 in wide, `#F5F7FA` fill, 1 px `#C7CDD6` border): a horizontal axis "Predicted focal Z (µm)", ticks 0/4/8/12/16/20. Above it a row of grey bins (`#DDE1E7`) with edges 0.5, 4.5, 8.5, 12.5, 16.5, 20.5 labelled #00–#04, bin #04 darker (`#BFC6CF`), captioned "Collection grid — 5 Jul · z₀ = 0.5 µm". Below the axis a second bin row, edges 2.645, 6.645, 10.645, 14.645, 18.645, 22.645, captioned "Reopen grid — 7 Jul · z₀ = 2.645 µm", its bins #03 and #04 outlined 1.5 px `#C0392B` and tagged "remaining". Between them, cell marks at fixed Z: filled `#1F2937` disks (measured), open `#98A1AC` rings (unmeasured), three grey 45°-hatched ✕ marks at Z 0.5–2.6 labelled "a few low cells excluded". A 2 px `#C0392B` arrow spans 0.5→2.645 labelled "z₀ +2.145 µm (≈ ½ of the 4 µm band)"; dashed grey drop lines from 16.5 and 20.5 show one collected band straddling two current bins. Right panel: red `!` badge over struck-out mono "bands_collected.add(mode_band_index)", ledger "784 of 2051 measured cells (38 %) shown 'remaining'", then a `#0F766E` "✓ FIXED" badge with mono "band_collection_status(band_cells, measured_ids)" and two mono list rows. Bottom: 3 px `#C0392B` rule plus 20 pt takeaway.

---

### F94 — A cosmetic try-block that could change the background subtraction of every spectrum

**Section:** Problems · **Priority:** core · **Type:** annotated code-structure diagram: the try stack with the analysis-affecting flag at the bottom, an exception short-circuit arrow, and the downstream blast radius

**Why this figure exists**

The audience's real question in the Problems section is *how does a scientific result change without anyone noticing?* This figure answers it with the cleanest mechanism in the repo: one boolean that decides whether the mean blank spectrum is subtracted from every cell's Raman spectrum was restored at the bottom of a `try` block full of brightness sliders and colour combos, because the struct carrying it is called `DisplayState` and its docstring said it "never touches the data or the coordinate math" — a sentence that was flatly false. Without this figure the talk has to assert "we found a silent-result bug", which is unfalsifiable; with it, the viewer sees the exact lexical position that made the failure silent and the exact log line that made it look harmless. It also carries the deck's most uncomfortable verification finding, which is the part a scientific audience will actually respect: the GUI golden pins `subtract_background: false`, which is *also* the dataclass default, so a restore that never happens fingerprints identically to one that succeeds — proved by reintroducing the bug and watching the full `save_session` golden pass. Skipping this figure loses the deck's argument that regression tests must be measured, not assumed.

**The one takeaway**

*The flag deciding whether the mean blank is subtracted from every cell's spectrum sat below ~35 cosmetic widget calls in one `try`, so a bad combo index would rebuild the whole analysis with the wrong preprocessing and log a hiccup.*

**What it must show**

All items verified read-only in the repo unless flagged.

- **The guarded block and its real address.** `TargetingWindow._restore_display_settings`, `src/raman/targeting/targeting_session.py:415–491`; the guarded `try` spans lines **445–491**. Repo prose (docstring at `targeting_session.py:421-422`, `app_state.py:53-55`, `src/test_display_restore.py:6`) says "roughly thirty-five widget calls that can raise"; an AST count of the block as it stands today gives **39 call expressions, 33 of them attribute calls, over 47 lines**. Show `≈35` and footnote the measured 39/33.
- **What is genuinely cosmetic inside it** (all read off lines 445–490): brightness/contrast for BF and FL (`_bc_vals`), FL colour combo, FL opacity slider, BF/FL layer visibility toggles, flat-field method combo + on/off checkbox, view flip H/V, view rotation, scale-bar re-counter, `_on_bc_target_changed` / `_apply_bc` / `_on_toggle_layers`.
- **The one thing that is not.** `subtract_background` — `DisplayState` field at `src/raman/core/app_state.py:61`, carrying the inline comment `# NOT display-only — see the class docstring`.
- **The false docstring, quoted.** Old text, preserved verbatim in the corrected docstring at `app_state.py:45-46` and in `RESEARCH_NOTEBOOK.md:6422-6423`: `"Display-only state: never touches the data or the coordinate math."`
- **The short-circuit and its log line.** `targeting_session.py:491` — `_logger.warning(f"[session] display restore skipped: {_de}")`. Level: WARNING; pinned as must-be-loud at `src/test_no_bare_prints.py:173`.
- **The blast radius, in order, with addresses.** (1) flag keeps the dataclass default `False` (`app_state.py:61`); (2) `recipe_from_explore_state` builds `BuildRecipe(background_on=bool(st.get("subtract_background")))` — `src/raman/analysis/build_recipe.py:257`; (3) `_maybe_autobuild` compares `recipe.signature()` against `art["built_from"]` and rebuilds — `src/raman/app/explore_window.py:1842–1857`; (4) ingest subtracts on the **RAW** spectra *before* preprocessing — `means_raw = _bg.subtract_background(means_raw, background)`, `src/raman/analysis/analysis_ingest.py:129`, and the same vector on per-point stacks at `:185`; `background` is the mean over collected blank-point spectra (`src/raman/imaging/background.py:30-49`, subtraction at `:72-88`).
- **Terminal consequence.** Everything reading `art["spectra"]` / `art["spectra_raw"]`: Group Stats permutation tests, the Results snapshot, ML features.
- **The golden-blindness proof.** Golden pins `subtract_background: false` = the default, so skipped and successful restores are the same fingerprint; with the bug reintroduced the full `save_session` golden **passed** (`RESEARCH_NOTEBOOK.md:6438-6441`).
- **The fix and the replacement guards.** Flag parsed and assigned **before** the `try` is entered — `targeting_session.py:443`; an unparseable block leaves it untouched and warns loudly (`:440`). Four tests in `src/test_display_restore.py`, three of which go red with the bug reintroduced: a **distinct** value (`True` ≠ default `False`), a **control** assertion (`assert "view_flip_h" not in w._state, "the display try did not fail — this test proves nothing"`), and an **AST structural** test that the assignment is not lexically inside that `try`.
- **Honest scope line.** Never observed in a real session — it requires a widget call to raise during load — so no recorded result is known to be affected (`RESEARCH_NOTEBOOK.md:6449-6453`).
- **No quantities are invented.** The number of cells affected is not a property of this bug; label it `Every cell in the session (n cells)` with no figure.

**Layout**

Canvas 13.333 × 7.5 in. Title band, then BODY 1.30–6.50 in, then the takeaway strip at 6.65 in.

**Panel A — "Before: one `try`, two kinds of state"** (columns 1–7; x 0.55 → 7.61 in, y 1.30 → 5.30 in; ~55 % of the body). Panel letter `A` at HEAD outside the top-left corner.
- y 1.48: the **problem badge** (0.26 in filled square, white `!`) plus a one-line problem name to its right.
- y 1.78–1.98: the **false-docstring quote**, one ANNOTATION line spanning the panel width, with the word `false` at the end.
- x 0.85 → 5.55, y 2.10 → 4.55: the **`try` container** — PAPER fill, 1 px `RULE` border, 4 px left accent bar in `UI-LAYER` (this is Qt-bound code). Mono LABEL `try:` at its top-left with the ANNOTATION address beneath.
- Inside it, seven **cosmetic bars**, each 0.24 in tall with a 0.06 in gap, x 1.05 → 5.35, `NEUTRAL-1` fill, mono LABEL text: brightness / contrast · FL colour + opacity · layer visibility · flat-field method · view flip + rotation · scale-bar re-counter · and a seventh collapsed bar in `NEUTRAL-2` reading `⋯ ≈35 widget calls that can raise`.
- x 1.05 → 5.35, y 4.15 → 4.47: the **flag row**, visually unlike the bars above it — PAPER fill, 1.5 px `PROBLEM` border, mono LABEL of the assignment, a 0.90 × 0.20 in `RAMAN-532` **spectrum sparkline** at its right end, and a `✕` overlay with the words `never assigned`.
- The **short-circuit arrow**: 2 px `PROBLEM` dashed (`4,3`), leaving the right edge of bar 3 at (5.35, 2.95), running right to x 6.15, down past the flag row to y 4.85, then left into the except row; `✕` at its midpoint (~6.15, 3.90); one ANNOTATION line rides it.
- x 0.85 → 6.60, y 4.72 → 5.12: the **except / log row** — two mono lines in `PROBLEM` plus an ANNOTATION note on its right.

**Panel B — "What it rebuilds"** (columns 8–12; x 7.83 → 12.78 in, y 1.30 → 5.30 in; ~30 %). Panel letter `B` outside top-left. A single **vertical causality chain**, five boxes at x 8.01 → 12.60, each 0.52 in tall, joined by 2 px solid `INK` arrows with filled triangular heads and a short verb phrase beside each:
1. y 1.55: flag keeps its default — PAPER fill, 1.5 px `PROBLEM` border. verb `feeds`
2. y 2.30: `BuildRecipe.signature()` / `background_on=`. verb `mismatches art["built_from"] →`
3. y 3.05: Explore autobuild rebuilds. verb `on the RAW spectra, before preprocessing`
4. y 3.80: the ingest call — one literal code line, with a `RAMAN-532` sparkline and the label `Every cell in the session (n cells)`.
5. y 4.60: terminal consequence chip — PANEL fill, 1.5 px `PROBLEM` border.

**Panel C — "Why the test could not see it, and what replaced it"** (x 0.55 → 10.03 in, y 5.56 → 6.50 in; ~15 %). One row, three zones separated by `RULE` hairlines:
- x 0.73 → 3.40: **FIX badge** (`✓`, `FIXED`) + one LABEL line + one ANNOTATION line.
- x 3.60 → 7.30: the **fingerprint-equality pair** — two `NEUTRAL-1` mono chips stacked 0.28 in apart with a large `=` between them in `PROBLEM`, and one ANNOTATION line beneath in `PROBLEM`.
- x 7.50 → 9.90: **GUARD chip** + three ANNOTATION bullets.

**Locator inset** bottom-right, 2.60 × 0.52 in, x 10.18 → 12.78, bottom edge y 6.55: 18-segment rail, six phase groups, active segment in the RE-JOIN phase, caption `S16 · RE-JOIN` — *presenter to confirm against F19's final rail; F19 lists S16 as the ingest choke-point while F20's ranges put RE-JOIN at S16–S18.*

Reading order: badge → docstring quote → try stack top-to-bottom → flag row → dashed arrow → log line → panel B chain downward → panel C left-to-right.

**Color & style application**

- `PROBLEM` `#C0392B` — the badge, the flag row's border and `✕`, the dashed short-circuit arrow, the `except` / log text, the border of the terminal-consequence chip, and the `=` and caption in the fingerprint pair. Crimson appears only as badges, borders, struck-out paths and text — never as a filled sibling of a green object (deuteranopia rule).
- `RAMAN-532` `#17A81A` — only the two **spectrum sparklines** (flag row, ingest box). This is the sole green in the figure; it marks the two places the flag actually reaches a spectrum. Thin polyline vs crimson badge/border: shape carries the distinction in greyscale.
- `FIX` `#0F766E` — the two chips in panel C (`✓ FIXED`, `✓ GUARD`) only, never as an area fill.
- `UI-LAYER` (`#EDD9CE` fill, `#A8623C` 1.5 px stroke) — the 4 px left accent bar on the `try` container, marking it as Qt-bound code.
- `NEUTRAL-1 #DDE1E7` / `NEUTRAL-2 #BFC6CF` — the cosmetic bars (value ladder only, no hue), and the fingerprint chips.
- `PANEL #F5F7FA`, `RULE #C7CDD6`, `INK #1F2937`, `INK-2 #5B6572` — panel fills, hairlines, primary and secondary type.
- Motifs reused: **problem badge** (§6.8), **fix badge** (§6.9), **causality arrow** — solid `INK`, filled triangular head, verb phrase (§6.7), **struck-out / forbidden path** — dashed `PROBLEM` with `✕` (§6.7), **spectrum sparkline** (§6.4), **architecture layer-block** accent bar (§6.11, accent only — no build-status stripe, nothing here is unbuilt).
- Type: Inter throughout; **JetBrains Mono** for every identifier, file address, key name and the three literal code lines. Exactly three full code lines are drawn, per §7.
- Takeaway strip: 3 px left rule in `PROBLEM` `#C0392B`.

**Annotations & callouts**

- Title: `A cosmetic try-block that could change the background subtraction of every spectrum`
- Section tag / ID: `PROBLEMS` · `F94`
- Panel heads: `A · Before: one try, two kinds of state` — `B · What it rebuilds` — `C · Why the test could not see it`
- Problem badge line: `Analysis flag restored inside a display-only try`
- Docstring quote: `DisplayState docstring, was: "Display-only state: never touches the data or the coordinate math."  — false (app_state.py:45)`
- Try container: `try:` · `targeting_session.py:445–491`
- Cosmetic bars: `brightness / contrast (BF, FL)` · `FL colour · FL opacity` · `BF / FL layer visibility` · `flat-field method + on/off` · `view flip H / V · view rotation` · `scale-bar re-counter · layer toggle` · `⋯ ≈35 widget calls that can raise`
- Bar footnote (ANNOTATION, `INK-2`): `repo's own count; the block today holds 39 call expressions (33 attribute calls) over 47 lines`
- Flag row: `self._state["subtract_background"] = _disp_state.subtract_background` · sparkline label `reaches every spectrum` · overlay `✕ never assigned`
- Arrow label: `any one raises → jump past the flag`
- Except row: `except Exception as _de:` / `_logger.warning(f"[session] display restore skipped: {_de}")` · note `WARNING — reads as a cosmetic hiccup`
- Panel B boxes: `subtract_background keeps its default (False)` / `app_state.py:61` — `BuildRecipe(background_on=…)` / `build_recipe.py:257` — `Explore autobuild rebuilds the art` / `explore_window.py:1842–1857` — `means_raw = _bg.subtract_background(means_raw, background)` / `analysis_ingest.py:129, 185 · background = mean blank spectrum (background.py:30–49)` / `Every cell in the session (n cells)` — `Group Stats permutation tests · Results snapshot · ML features` / `all read art["spectra"]`
- Panel B verbs: `feeds` · `mismatches art["built_from"] →` · `on the RAW spectra, before preprocessing` · `and everything downstream`
- Panel C left: `✓ FIXED` · `Flag restored FIRST, above the try` · `targeting_session.py:443 · a corrupt block leaves it untouched and warns loudly (:440)`
- Panel C middle: `restore skipped   → subtract_background: false` · `=` · `restore succeeds  → subtract_background: false` · `Identical fingerprint. With the bug reintroduced, the full save_session golden PASSED.`
- Panel C right: `✓ GUARD` · `4 tests · test_display_restore.py` · `value ≠ default (True)` · `control: assert the try really did fail` · `AST: assignment not inside the try`
- Provenance footnote (ANNOTATION, `INK-2`, under panel C): `Never observed in a real session — it needs a widget call to raise during load. RESEARCH_NOTEBOOK.md:6404–6453`
- Locator caption: `S16 · RE-JOIN`
- Takeaway: `A flag deciding the background subtraction of every spectrum sat below ~35 cosmetic widget calls in one try.`

**Deliberately omitted**

- The other 28 cosmetic calls listed individually — the count is the point, not the roster.
- Napari/Qt window chrome and the actual Display panel pixels — the figure is about lexical position, not UI.
- The `~86-key untyped self._state bag` external-review thread (`REVIEW_FINDINGS.md:30`) — its own figure; a pointer here would open a second takeaway.
- The five sibling session restore sub-blocks (landmarks, gates, labels, bands, results) — the audit that would name them was explicitly not done.
- Any cell count, spectrum count or timing — none is a property of this defect, so none may be drawn.

**Data / assets needed**

None — fully schematic; every string above is verified in-repo and printable as-is. Sources, all read-only: `src/raman/targeting/targeting_session.py:415–491`, `src/raman/core/app_state.py:41–88`, `src/raman/app/explore_window.py:1813,1842–1857`, `src/raman/analysis/build_recipe.py:257`, `src/raman/analysis/analysis_ingest.py:129,185`, `src/raman/imaging/background.py:30–49,72–88`, `src/test_display_restore.py`, `src/test_no_bare_prints.py:154,173`, `RESEARCH_NOTEBOOK.md:6404–6453`, `docs/planning/REVIEW_FINDINGS.md:30`. The presenter must supply or confirm exactly one thing: the **locator stage index** `S16 · RE-JOIN` against F19's final S1–S18 rail; until confirmed, print `[PLACEHOLDER — presenter to supply] · RE-JOIN`.

**Prompt for a graphics AI**

Flat 13.333 × 7.5 in slide, white, Inter type, mono code, no shadows or 3D. Title top-left "A cosmetic try-block that could change the background subtraction of every spectrum"; `PROBLEMS` and `F94` top-right in grey `#5B6572`. Left panel (55 %): a crimson `#C0392B` `!` badge, a grey quoted-docstring line ending "— false", then a tall white box labelled `try:` with a 4 px `#A8623C` left bar. Inside, seven stacked grey `#DDE1E7` bars naming cosmetic settings, the last reading `⋯ ≈35 widget calls that can raise`; beneath them a white row outlined 1.5 px `#C0392B` reading `_state["subtract_background"] = …`, with a thin green `#17A81A` squiggle and a red `✕ never assigned`. A 2 px dashed `#C0392B` arrow leaves bar 3, loops down past that row with a `✕`, ending at crimson text `[session] display restore skipped`. Right panel: five boxes stacked vertically, joined by black filled-head arrows — default flag, `BuildRecipe(background_on=…)`, Explore autobuild, `subtract_background(means_raw, background)` with a green squiggle, then a crimson-outlined chip "Group Stats · Results · ML features". Bottom strip: a teal `#0F766E` `✓ FIXED` chip, two identical grey chips reading `subtract_background: false` joined by a red `=`, a `✓ GUARD` chip. Bottom-right: an 18-segment grey rail, one segment `#46618C`, captioned `S16 · RE-JOIN`. Footer: 3 px `#C0392B` rule plus one sentence.

---

### F95 — One cell, three different 'the' spectra: an aggregation order nobody has chosen

**Section:** Problems · **Priority:** core · **Type:** schematic: raw sub-point spectra fanning into three labelled pipelines with file:line tags, converging on three different per-cell vectors

**Why this figure exists**
Every talk about this platform says "the cell's Raman spectrum" as if that phrase names one array. It does not: a cell is measured at several sub-points, and the app ships three different recipes for collapsing those sub-points into one per-cell vector, in two different operator orders. Because despiking, arPLS baselining and L2 normalisation are nonlinear, `preprocess(mean(points))` and `mean(preprocess(points))` return different numbers on the same raw data — so the published ρ ≈ 0.42 live/dead baseline and the nucleus-vs-cytoplasm paired test are not built from the same definition of a cell. Without this slide the audience assumes the input to the model is a settled object, and the honest thing the project actually did — pull the fix forward to gate the analysis surface rather than bury it in ML prep — reads as ordinary housekeeping instead of a scientific decision. With it, an open decision presented deliberately becomes a credibility asset.

**The one takeaway**
*Three shipped code paths turn one cell's sub-point spectra into three different per-cell vectors, and no saved artifact records which one produced a given number — so "the" per-cell spectrum is currently undefined.*

**What it must show**

*Verified source-side facts (left block)*
- One cell is measured at several sub-points named `c{cell_id}_p{k}` — `p0` is the centre, the rest are shape-adaptive (`src/raman/session/pointlist_results.py:30,178`; `configs/config.yaml:180` `points_per_cell: 5`).
- Real per-cell point count is lower than the config default: **~2.6 points per cell** on the real Huh7 session (`docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md:419`). Draw **three** sub-points — do not draw five.
- Raw spectra are WITec CCD counts on **1024 native wavenumbers**; the real session matrix is **2,051 cells × 1024** (`RESEARCH_NOTEBOOK.md:2211, 7059`).

*Verified pipeline facts (the five steps, in the order the code runs them)*
`RamanPreprocessor.transform` = **crop → despike → arPLS baseline → Savitzky-Golay → L2 normalise** (`src/raman/imaging/preprocess.py:205-239`). Note the module docstring at `:10-11` lists despike before crop; the implementation note at `:13-17` and the code itself put **crop first** — draw the code order.
- Crop window `[370.0, 3100.0] cm⁻¹`, keeping **668 of 1024** wavenumbers (`configs/config.yaml:60`; `RESEARCH_NOTEBOOK.md:2211-2215`).
- Whitaker-Hayes despike, `|modified-z| > 7.0`, ±4-point fill (`configs/config.yaml:55-56`; `preprocess.py:52-75`) — **nonlinear** (conditional per-point replacement).
- arPLS baseline, `lam = 1e6`, per spectrum (`configs/config.yaml:64-65`; `preprocess.py:219-224`) — **nonlinear** (iteratively reweighted).
- Savitzky-Golay, window 9, polyorder 3 (`configs/config.yaml:70-71`) — **linear**, commutes with averaging.
- L2 row normalise (`configs/config.yaml:74-75`; `preprocess.py:236-239`) — **nonlinear**.
- So the precise, defensible statement is: **crop and Savitzky-Golay commute with the mean; despike, arPLS and L2 do not.** Three of five steps break commutation.

*Verified path facts (the three lanes) — these are the figure*

| Lane | What it computes | Verified anchors | Output object |
|---|---|---|---|
| **A — mean of raw, then preprocess** | mean over raw sub-points → subtract mean blank → full 5-step preprocess | `pointlist_results.py:190`; `analysis_ingest.py:129` (background), `:149` (`fit_transform`) | `art["spectra"]` (float32 stored, float64 computed) |
| **B — preprocess each point, then mean** | full 5-step preprocess **per point** → mean(nuclear) − mean(cytoplasm) | `analysis_ingest.py:190` (`preprocessor.transform(stack)` → `art["point_spectra"]`); `nucleus_points.py:80` | `deltas` row, one per paired cell |
| **C — mean of raw, background + crop only** | mean over raw sub-points → subtract mean blank → searchsorted crop to A's window; **no** despike/arPLS/SG/L2 | `coprimary.py:41-68`, background at `:61`, crop at `:65-67`; input `br.spectra` is the same mean from `pointlist_results.py:190` | `RawCoprimary.X` |

*Consumers, verified (one short line per lane)*
- A → Two-Band Scatter and the Explore gate (`explore_window.py:539-541`), Group-Stats preprocessed arm (`results_window.py:182`), Results snapshot / `results.csv` PCA + `cluster_kmeans3` (`results_snapshot.py:43`), UMAP/t-SNE embeddings.
- B → Ask tab, nucleus-vs-cytoplasm paired permutation test (`ask_panel.py:574, 678`).
- C → the **deliberate** RAW co-primary arm reported beside A in Group-Stats and Ask (`group_stats_panel.py:225`; `ask_panel.py:252, 426`; `band_assignments_panel.py:309`).

*Status facts*
- Published **ρ ≈ 0.42** (continuous live/dead Spearman; binary AUC ≈ 0.69, single batch, random k-fold) was measured under lane **A** (`docs/superpowers/plans/2026-07-15-experiment-plate-ml-program-plan.md:419`; `docs/superpowers/specs/2026-07-15-ml-tab-design.md:24`).
- The ML run manifest records the **preprocessor but not the aggregation operator** → "a model isn't reproducible-to-number" (`docs/superpowers/planning-gaps-and-decisions.md:107`).
- Open, owned by Herb, flagged ★ = affects published numbers; to be decided by a **pre-registered cross-validated predictive ρ** on held-out cells with bootstrap CIs, tie → the physically-motivated operator; **pulled forward to gate the Phase-3 analysis surface** (`planning-gaps-and-decisions.md:53, 68-72, 154`; `docs/superpowers/specs/2026-07-20-plate-plan-codebase-review.md:47, 76, 105-111`).

**Correction to the supplied brief (verified, and it strengthens the figure)**
The brief calls these "three non-commuting **orders**". Strictly there are **three vectors but two orders**: lanes A and C both average the raw sub-points first and differ only in how much of the pipeline they then run (C is the intentional raw co-primary arm, `coprimary.py:1-18`); **lane B alone inverts the order**. Label the figure accordingly — "three definitions, one inverted order" is both truer and sharper, because it isolates B as the unreconciled path rather than indicting a deliberate sensitivity arm. Also correct the cited range `coprimary.py:50-68` → the function spans `:41-68`.

**Layout**

Single panel, no sub-panel letters. Strict left-to-right reading in three bands.

- **Left block, columns 1–3 (≈2.7 in wide, full body height, ≈22 % of canvas).** Top: one Huh7 cell glyph (near-circular, aspect 1.1, width 0.9 in) with a nucleus glyph off-centre, and **three** filled laser-spot disks — one inside the nucleus, two in the cytoplasm — labelled `c1234_p0`, `c1234_p1`, `c1234_p2`. Annotation beneath the glyph: `not to scale`. Below it, three stacked spectrum sparklines (aspect 4:1, 1.9 in wide, 0.42 in tall, 0.14 in apart), the top one aligned with the nuclear point. Caption under the stack, two lines.
- **Centre, columns 4–10 (≈6.4 in wide, ≈52 %).** Three stacked lane panels, each 1.55 in tall with 0.26 in vertical gutters, `PANEL` fill, 1 px `RULE` border. Each lane is a left-to-right chain of 2–3 operator chips (each 1.5–2.3 in wide, 0.52 in tall) joined by 2 px dataflow arrows. Lane heading sits at the lane's top-left inside the panel, in caps. A mono `file:line` tag sits directly beneath the chip that performs the operation, in `INK-2`, at ANNOTATION size.
- **Right block, columns 11–12 (≈1.9 in wide, ≈16 %).** Three output sparklines, one per lane, vertically centred on their lane, each 1.5 in wide × 0.42 in tall and **visibly different in shape from the other two**. Directly under each: its real object name in mono, then its consumer in one short line.
- **Full-width rule under the three lanes** (y ≈ 6.05 in): a single 1 px `RULE` hairline, then one centred LABEL-weight line stating the non-commutation fact.
- **Badges.** An `OPEN` badge (problem geometry, `PANEL` fill, 1.5 px `PROBLEM` outline, `!`) at lane B's top-left, outside the panel. A single `PROBLEM`-coloured consequence chip riding the right edge of lane A's output.
- **Locator inset** bottom-right, 2.60 × 0.52 in, caption `S16–S17 · RE-JOIN`.
- **Takeaway strip** full width from y = 6.65 in, 3 px left rule in `PROBLEM`.

No axes are drawn — every spectrum here is a sparkline motif, not a plot. Because none of the six drawn curves is measured, the phrase `SCHEMATIC — NOT MEASURED` appears **once**, in `INK-2` at ANNOTATION size, at the bottom-left of the left block, and every sparkline uses a dashed stroke.

**Color & style application**

- `RAMAN-532` `#17A81A` — every spectrum sparkline (three raw inputs, three outputs) and the three laser-spot disks. This is the only hue on a data mark; the three outputs are separated by **position and direct label**, not colour.
- `CELL-EDGE` `#E8B10A` — the cell outline only, 2 px closed stroke. `BF` fill `#E9EBEE` inside.
- `NUCLEUS` `#00A6C0` — the nucleus ellipse (1.5 px stroke, 18 % tint fill). This is load-bearing: it is what makes lane B's nuclear/cytoplasm split legible.
- `PROBLEM` `#C0392B` — the `OPEN` badge outline and `!`, the lane-B heading rule, and the consequence chip text. No crimson data mark anywhere, so it never becomes a same-shape sibling of the green.
- `SOFTWARE` `#46618C` — a 4 px left accent bar on every operator chip (all four cited modules are pure, Qt-free). No `UI-LAYER` tint is needed.
- `PANEL` `#F5F7FA` / `RULE` `#C7CDD6` / `INK` `#1F2937` / `INK-2` `#5B6572` — lane panels, hairlines, type, and the `file:line` tags.
- `NEUTRAL-2` `#BFC6CF` — the lane-C chip that is *absent* (the four skipped preprocessing steps) is drawn as an empty dashed outline in `NEUTRAL-3` `#98A1AC` with the words `not applied`, so the missing operators are visible rather than merely omitted.
- **No `FIX` teal anywhere.** Nothing here is fixed; using the fix badge would misstate the status.
- Motifs reused: cell glyph, nucleus glyph, laser-spot glyph, spectrum sparkline, dataflow arrow, problem badge (`OPEN` variant). Dashes `4,3` at 1×.

**Annotations & callouts**

Title: `One cell, three different 'the' spectra: an aggregation order nobody has chosen`
Section tag (right): `PROBLEMS` · Figure ID: `F95`

Left block:
- `One cell, 3 sub-points`
- `c1234_p0` · `c1234_p1` · `c1234_p2`
- `not to scale`
- `3 raw sub-point spectra — Intensity (CCD counts) vs Raman shift (cm⁻¹), 1024 wavenumbers`
- `~2.6 points per cell on the real session`
- `SCHEMATIC — NOT MEASURED`

Lane A heading: `A · MEAN OF RAW, THEN PREPROCESS`
- chips: `mean over sub-points` → `− mean blank spectrum` → `crop · despike · arPLS · SG · L2`
- tags: `pointlist_results.py:190` · `analysis_ingest.py:129` · `analysis_ingest.py:149`
- code line (mono, 1 of 3): `spectra[row] = np.mean(np.stack(list(subs.values())), axis=0)`
- output: `art["spectra"] — 668 wavenumbers` / `Explore gate · Group-Stats · Results · embeddings`
- consequence chip: `published ρ ≈ 0.42 was measured here`

Lane B heading: `B · PREPROCESS EACH POINT, THEN MEAN` — with the `OPEN` badge: `! ORDER INVERTED — NEVER A/B'd`
- chips: `crop · despike · arPLS · SG · L2 (per point)` → `mean(nuclear) − mean(cytoplasm)`
- tags: `analysis_ingest.py:190` · `nucleus_points.py:80`
- code line (2 of 3): `rows.append(np.mean(nuc, axis=0) - np.mean(cyt, axis=0))`
- output: `deltas — one row per paired cell` / `Ask tab · nucleus vs cytoplasm paired test`

Lane C heading: `C · MEAN OF RAW, BACKGROUND + CROP ONLY`
- chips: `mean over sub-points` → `− mean blank spectrum` → `crop to A's window` → dashed empty chip `despike · arPLS · SG · L2 — not applied`
- tags: `pointlist_results.py:190` · `coprimary.py:61` · `coprimary.py:65-67`
- output: `RawCoprimary.X` / `RAW co-primary arm — deliberate, reported beside A`

Non-commutation line (full width, LABEL weight): `Crop and Savitzky-Golay commute with the mean. Despike, arPLS and L2 do not — 3 of 5 steps.`
Second line (ANNOTATION, `INK-2`): `No saved artifact records which operator produced a number: the ML run manifest stores the preprocessor, not the aggregation.`
Third line (ANNOTATION, `PROBLEM`): `OPEN — decision owner Herb. To be settled by a pre-registered cross-validated ρ on held-out cells; gates the Phase-3 analysis surface.`
Optional divergence callout, only if the presenter runs the A/B: `Median |A − B| across 2,051 cells: [PLACEHOLDER — presenter to supply]`

Locator caption: `S16–S17 · RE-JOIN`

Takeaway strip: `Three shipped code paths build three different per-cell vectors from one cell, and nothing records which one made a number — "the" per-cell spectrum is undefined.`

**Deliberately omitted**

- Actual arPLS/despike parameter values inside the chips — the takeaway depends on *nonlinearity*, not on `lam = 1e6`.
- Wavenumber axes, ticks and intensity scales on the six sparklines — they are motifs standing for "a spectrum", and drawing axes would invite reading fabricated magnitudes.
- A fourth path (the ML tab's pooled-token vector) — it is specified, not built, and a fourth lane breaks the nine-object ceiling.
- The blank-spectrum derivation and `n_blanks` bookkeeping — real, but it is identical in lanes A and C and so carries no contrast.
- Any `FIX` badge, arrow or teal — the decision is open, and showing a fix would be the one dishonest mark on the slide.

**Data / assets needed**

Fully schematic — no export required, and the figure is safe to build with invented curve *shapes* provided each carries the dashed stroke and the single `SCHEMATIC — NOT MEASURED` label. Every label, file path, line number, parameter and count in this brief is verified against the repo at the paths cited above; nothing further must be sourced. Two optional upgrades, both requiring the presenter to run code that does not yet exist: (1) three real sub-point spectra for one cell from `MergedResult.point_spectra` in the session `Save_Session_21_Date_7_7_26.zip`, to replace the schematic inputs; (2) the measured A-versus-B divergence, which is exactly the pre-registered A/B this figure says has not been run — until then it stays `[PLACEHOLDER — presenter to supply]`.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in light-background schematic, Inter type, no shadows or 3D. Left fifth: a pale grey cell blob outlined 2 px amber `#E8B10A` containing a cyan `#00A6C0` nucleus ellipse and three green `#17A81A` dots labelled `c1234_p0`, `c1234_p1`, `c1234_p2`; beneath it three dashed green sparkline curves captioned `3 raw sub-point spectra — Intensity (CCD counts) vs Raman shift (cm⁻¹), 1024 wavenumbers` and `SCHEMATIC — NOT MEASURED`. Centre: three stacked pale panels (`#F5F7FA`, 1 px `#C7CDD6` border), each a left-to-right chain of rounded-free rectangular chips with a 4 px blue `#46618C` left bar, joined by grey `#5B6572` arrows, headed `A · MEAN OF RAW, THEN PREPROCESS`, `B · PREPROCESS EACH POINT, THEN MEAN`, `C · MEAN OF RAW, BACKGROUND + CROP ONLY`, with small monospace tags `pointlist_results.py:190`, `analysis_ingest.py:149`, `nucleus_points.py:80`, `coprimary.py:65-67`. Panel B carries a crimson-outlined `#C0392B` badge `! ORDER INVERTED — NEVER A/B'd`. Right fifth: three visibly different dashed green sparklines labelled `art["spectra"]`, `deltas`, `RawCoprimary.X`. One centred line below: `Crop and Savitzky-Golay commute with the mean. Despike, arPLS and L2 do not — 3 of 5 steps.`

---

### F96 — One NaN pixel manufactured a significant band - and switched the FWER correction off

**Section:** Problems · **Priority:** core · **Type:** two-branch causal chain with code lines (fabricated band / disabled FWER) plus a small status card: one closed, two open

**Why this figure exists**
Every audience for a virtual-staining platform eventually asks the hard version of the question: not "is your biology right?" but "how do you know your statistics engine is right?" This figure answers it with the project's own worst bug, told in full. A single non-finite value in one cell's spectrum did not crash anything and did not produce a missing result — it produced a confidently wrong one, and in the same stroke disabled the family-wise-error correction that exists to catch exactly that class of wrongness. Without this slide the presenter is claiming an unaudited engine and inviting the room to imagine failure modes; with it, the presenter names a real defect, shows the two-line mechanism, shows the mutation-proven guard that closed it, and — critically — shows two subtler estimator issues still on the books as OPEN rather than quietly absent. That last move is what converts a bug story into a credibility story.

**The one takeaway**
*One non-finite value makes the observed difference NaN, so the null counter never increments (NaN ≥ x is False) and that wavenumber reports p = 1/(N+1) — while the same NaN turns the max-statistic FWER threshold into NaN and makes every corrected test False.*

**What it must show**

All items verified read-only against the repo on 2026-07-21; line numbers are current at commit `fe28437` (branch `main`).

*The trigger*
- One cell, one non-finite value anywhere in its spectrum row. Realistic causes named by the review: **a bad CCD pixel · a saturated readout · a pathological baseline** (`docs/planning/REVIEW_FINDINGS.md:98`).
- The array it poisons: `spectra`, shape `(n cells × n wavenumbers)`; the run tests **≈600 wavenumbers** after the config crop to **[370, 3100] cm⁻¹** (`configs/config.yaml:60`; scale claim at `docs/planning/REVIEW_FINDINGS.md:159`).
- The fork: `obs = spectra[mask_b].mean(0) − spectra[~mask_b].mean(0)` (`group_stats.py:180`) → `obs[w] = NaN` at that one wavenumber.

*Branch 1 — a band is manufactured* (all `src/raman/analysis/group_stats.py`)
- Literal code line 1 of 3: `count_ge += d >= abs_obs` (`:205`).
- Mechanism, in words: `NaN >= x` is False for every permutation, so the counter for that wavenumber stays at 0 for all N draws.
- Outcome: `p_raw = (count_ge + 1) / (n_perm + 1)` (`:89`) collapses to **1/(N+1) — the smallest p this estimator can produce**.
- Real magnitudes, both verified: the function default is `n_perm = 10000` (`:146`, `:434`) → **p ≈ 9.999 × 10⁻⁵**; the Group Stats panel's spin box ships at **N = 5000** (`group_stats_panel.py:44`, range 200–500000) → **p ≈ 2.0 × 10⁻⁴**. *(Correction to the source material, which quoted 10000 as "the app default": 10000 is the API default, 5000 is the shipped GUI default.)*

*Branch 2 — the correction is switched off* (same module)
- Literal code line 2 of 3: `null_max[i] = d.max()` (`:206`).
- Mechanism, in words: one NaN in `d` makes the per-permutation max NaN, so `fwer_threshold = np.quantile(null_max, 1 − alpha)` (`:90`) is NaN, and `fwer_sig = abs_obs > fwer_threshold` (`:91`) is **False everywhere**.
- Double damage worth saying out loud: the fabricated band is not caught, **and** any genuine band in the same run loses its corrected mark — the max-statistic FWER control is inert for the whole run (`docs/planning/REVIEW_FINDINGS.md:98`).

*The fix*
- Literal code line 3 of 3: `finite = np.isfinite(spectra).all(axis=1)` (`group_stats.py:171`), applied **before grouping**.
- It is a **DROP, not an impute** — deliberately, "so the co-primary RAW and preprocessed paths agree on which cells enter the test" (`group_stats.py:169–170`; `RESEARCH_NOTEBOOK.md:4962–4964`).
- Applied at five entry points: `permutation_test:171` · `equivalence_test:262` · `paired_equivalence_test:325` · `paired_permutation_test:460` · `storage_qc.jt_trend_test:243`. The pattern already existed three functions away in `correlation.spearman_perm:72` and in `results_snapshot.compute_snapshot` — it just had not been applied to the primary engine.
- **No-op on clean data.** It can change which wavenumbers are reported significant *only* for datasets that contained a non-finite value (`RESEARCH_NOTEBOOK.md:4947–4949`).
- **Mutation-proven:** `test_a_nan_cell_is_dropped_not_turned_into_a_false_positive_band` (`test_group_stats.py:37`) plants NaN at cell 0, wavenumber index 15 (a genuinely null band), runs `n_perm=2000, alpha=0.05, seed=0`, and asserts `not fwer_sig[15]`, `p_raw[15] > 0.05`, and that the planted signal at index 6 is still detected. With the filter removed it reddens; with it restored it passes (`RESEARCH_NOTEBOOK.md:4972–4975`). Sibling guard: `test_paired_test_drops_a_nan_cell` (`test_group_stats.py:54`).
- Provenance: found by an independent **13-agent dual-expert review — 5 developer lenses + 5 big-data data-scientist lenses + synthesis + prioritization, overnight 2026-07-12** (`docs/planning/REVIEW_FINDINGS.md:3`).

*Status card — three ways a permutation p-value could lie*
- **1. CLOSED** — the NaN false-positive / disabled-FWER pair above. Status: FIXED, guard mutation-proven.
- **2. OPEN** — *FDR set assumes monotonicity.* The permutation-FDR takes the smallest threshold with estimated FDR ≤ α and marks everything above it significant, but `exp_v / r_obs` is not guaranteed monotone in threshold, so the selected set can include wavenumbers whose local estimated FDR exceeds α (`group_stats.py:96–99`; `docs/planning/REVIEW_FINDINGS.md:167–168`).
- **3. OPEN** — *the correction masks omit the observed labelling.* `p_raw` uses the Phipson–Smyth `(count + 1)/(N + 1)` convention (`:89`), but `fwer_threshold` (`:90`) and `exp_v = null_exceed / n_perm` (`:93`) do not count the observed labelling as one draw — making the corrected masks marginally anti-conservative relative to the raw p column.
- Both open items are one tracked, locked backlog entry: **E1 — FDR step-up monotonicity + Phipson–Smyth (count+1)/(N+1) consistency in `_finalize`**, under the heading "ALL LOCKED (change published numbers)" (`docs/planning/ARCH_BACKLOG.md:399–400`).
- Optional honest footnote, verified: unlike `CorrResult.n_dropped` (`correlation.py:27`) and `JTResult.n_dropped` (`storage_qc.py:181`), `PermResult` carries **no** `n_dropped` field — in the permutation tests the drop is visible only through the reported `n_a` / `n_b`, which are computed after the filter.

**Layout**

One 16:9 canvas, 13.333 × 7.5 in. Two panels, an 8 + 4 column split. Panel **A** (the causal chain) x 0.55 → 8.65 in; Panel **B** (the status card) x 8.87 → 12.78 in. Body region y 1.30 → 6.45 in. Panel letters `A` and `B` at HEAD size, top-left outside each panel box. Reading order: down the left panel top→bottom, then right into the card.

*Panel A — four stacked rows, each the full 8.10 in panel width, 1 px `RULE` hairlines between rows.*

1. **TRIGGER row, y 1.45 → 2.45.** Left, x 0.75 → 2.05: a matrix glyph — 5 rows × 12 columns of 0.13 in squares, 0.02 in gaps, all `NEUTRAL-1` fill with `RULE` hairlines, **exactly one square** (row 1, column 8) filled `PROBLEM` and carrying `NaN` in white ANNOTATION mono. Above it, a 0.30 in Huh7 cell glyph (`CELL-EDGE` 2 px stroke, `BF` fill) with one filled `RAMAN-532` laser-spot disk on it and a short `RAMAN-532` spectrum sparkline (aspect 4:1) running right, broken by a 0.10 in `PROBLEM` `✕` at the bad sample. Caption beneath the matrix in ANNOTATION `INK-2`: `spectra (n cells × n wavenumbers)`. Centre: one 2 px solid `INK` causality arrow (filled triangular head) to x 4.20 in, verb phrase above in LABEL. Right, x 4.35 → 6.15 in: the FORK NODE — a `PANEL` box with a 1.5 px `PROBLEM` border containing `obs[w] = NaN` in LABEL mono `PROBLEM`. Two 2 px `INK` causality arrows leave its right edge and split down into rows 2 and 3.
2. **BRANCH 1 row, y 2.60 → 3.95.** A `PANEL` band with a 4 px `PROBLEM` left accent bar. Left-to-right inside: ALL-CAPS LABEL heading `BRANCH 1 — A BAND IS MANUFACTURED`; the code line `count_ge += d >= abs_obs` in LABEL mono on a 1 px `RULE`-bordered white strip, with `group_stats.py:205` in ANNOTATION mono `INK-2` beneath; a causality arrow labelled `NaN ≥ x is False — the counter never increments`; then the outcome expression `p_raw = 1 / (N + 1)` typeset in LABEL (not mono, so the 3-code-line budget holds), with `N = 5000 (panel default) → p ≈ 2.0 × 10⁻⁴ · N = 10000 (API default) → p ≈ 1.0 × 10⁻⁴` in ANNOTATION beneath. Far right of the row, a 1.9 × 0.44 in `PROBLEM`-bordered chip, `PANEL` fill: `REPORTED: HIGHLY SIGNIFICANT` in `PROBLEM` LABEL caps.
3. **BRANCH 2 row, y 4.10 → 5.45.** Same geometry, same 4 px `PROBLEM` accent. Heading `BRANCH 2 — THE CORRECTION SWITCHES OFF`; code line `null_max[i] = d.max()` with `group_stats.py:206`; causality arrow labelled `one NaN → the max-null is NaN → the FWER threshold is NaN`; then, in LABEL, `every corrected test evaluates False`. Outcome chip at the right: `FWER CONTROL INERT FOR THE RUN`, `PROBLEM` border, plus ANNOTATION beneath the chip: `the fabricated band is not caught — and a genuine band loses its corrected mark`.
4. **FIX row, y 5.60 → 6.32.** A single full-width band, `PANEL` fill, 2 px `FIX` border (the only 2 px border in the figure), with two short 2 px `FIX` arrows rising from its top edge into rows 2 and 3 to show it closes both. A `FIX` badge at its top-left, outside the box: 0.26 in `FIX` rounded square with a white `✓` then `FIXED` in ANNOTATION caps. Inside, left→right: the code line `finite = np.isfinite(spectra).all(axis=1)` in LABEL mono, `group_stats.py:171` beneath; then three ANNOTATION lines stacked — `DROP, not impute — so the co-primary RAW and preprocessed arms test the same cells`, `applied at 5 entry points · no-op on clean data`, `mutation-proven: test_group_stats.py:37 goes RED with the filter removed`.

*Panel B — the status card, x 8.87 → 12.78 in, y 1.30 → 5.85 in.* `PANEL` fill, 1 px `RULE` border, 0.18 in inner padding. HEAD title at the top: `Three ways a permutation p-value could lie`. Below it three rows of equal height (≈1.25 in each), separated by 1 px `RULE` hairlines. Each row: a 0.26 in badge at the left, then a LABEL one-line name, then two ANNOTATION lines (mechanism, then module:line). Row 1 badge = `FIX` square with white `✓`, status word `CLOSED`. Rows 2 and 3 badges = the OPEN variant — `PANEL` fill with a 1.5 px `PROBLEM` outline and a `PROBLEM` `!` — status word `OPEN`. Footer strip inside the card, ANNOTATION `INK-2`: `both OPEN items = ARCH_BACKLOG E1 — LOCKED: changing them changes published numbers`.

*Locator inset:* bottom-right, right edge on the right margin, bottom edge y = 6.45 in, size 2.60 × 0.52 in. Standard 18-segment rail, six phase groups, active segment filled `SOFTWARE` `#46618C` with a 1 px `INK` outline. Caption `S17 · RE-JOIN` — confirm the index against F19's final rail; the phase is the fixed part.

*Takeaway strip:* from y 6.65 in, height 0.45 in, full width. 3 px left rule in `PROBLEM` `#C0392B`, then the takeaway sentence in HEAD 20/600 `INK`.

**Color & style application**

- `PROBLEM` `#C0392B` — the single NaN square, the fork-node border, both branch accent bars, both outcome chips, the two OPEN badge outlines, the takeaway strip rule. It is the figure's dominant semantic colour.
- `FIX` `#0F766E` — the fix band's 2 px border, the two closing arrows, the `✓` badge, the CLOSED row badge. Never used as an area fill.
- `RAMAN-532` `#17A81A` — **only** the laser-spot disk and the spectrum sparkline in the trigger, i.e. the physical register. Per the deuteranopia rule, green and crimson are never the two arms of one contrast here: green appears once, as a spectrum glyph; crimson only as badges, accents and struck outcomes.
- `CELL-EDGE` `#E8B10A` — the 2 px cell-glyph outline, nothing else. `BF` `#E9EBEE` — cell fill.
- `NEUTRAL-1` `#DDE1E7` + `RULE` `#C7CDD6` — the clean squares of the spectra matrix (non-semantic).
- `SOFTWARE` `#46618C` — the locator inset's active segment only.
- `INK` `#1F2937` — causality arrows (filled triangular heads), code text, headings. `INK-2` `#5B6572` — module:line provenance, units, all secondary annotation.
- Motifs reused verbatim: cell glyph (§6.1), laser-spot glyph (§6.3, annotated `not to scale`), spectrum sparkline (§6.4), causality arrow (§6.7), problem badge (§6.8), fix badge and its OPEN variant (§6.9).
- Exactly **three** literal code lines on the canvas (`:205`, `:206`, `:171`), per §7. Every other expression is typeset LABEL text, not mono.

**Annotations & callouts**

- Title: `One NaN pixel manufactured a significant band - and switched the FWER correction off`
- Section tag / ID: `PROBLEMS` · `F96`
- Trigger: `one cell · one non-finite value` / `bad CCD pixel · saturated readout · pathological baseline` / `spectra (n cells × n wavenumbers)` / `≈600 wavenumbers tested per run, cropped to 370–3100 cm⁻¹`
- Fork: `obs[w] = NaN`
- Branch 1: `BRANCH 1 — A BAND IS MANUFACTURED` / `count_ge += d >= abs_obs` / `group_stats.py:205` / `NaN ≥ x is False — the counter never increments` / `p_raw = 1 / (N + 1)` / `N = 5000 (panel default) → p ≈ 2.0 × 10⁻⁴ · N = 10000 (API default) → p ≈ 1.0 × 10⁻⁴` / `REPORTED: HIGHLY SIGNIFICANT`
- Branch 2: `BRANCH 2 — THE CORRECTION SWITCHES OFF` / `null_max[i] = d.max()` / `group_stats.py:206` / `one NaN → the max-null is NaN → the FWER threshold is NaN` / `every corrected test evaluates False` / `FWER CONTROL INERT FOR THE RUN` / `the fabricated band is not caught — and a genuine band loses its corrected mark`
- Fix band: `FIXED` / `finite = np.isfinite(spectra).all(axis=1)` / `group_stats.py:171` / `DROP, not impute — so the co-primary RAW and preprocessed arms test the same cells` / `applied at 5 entry points · no-op on clean data` / `mutation-proven: test_group_stats.py:37 goes RED with the filter removed`
- Card: `Three ways a permutation p-value could lie` / `CLOSED — NaN cell fabricates a band and disables FWER · fixed + mutation-proven · group_stats.py:171` / `OPEN — FDR set assumes monotonicity: exp_v / r_obs need not be monotone in threshold · group_stats.py:96–99` / `OPEN — corrected masks omit the observed labelling that (count+1)/(N+1) includes · group_stats.py:89–93` / `both OPEN items = ARCH_BACKLOG E1 — LOCKED: changing them changes published numbers`
- Provenance line (ANNOTATION, `INK-2`, under Panel A row 4): `found by an independent 13-agent dual-lens review, 2026-07-12 — docs/planning/REVIEW_FINDINGS.md`
- Locator: `S17 · RE-JOIN`
- Takeaway: `A single NaN froze the null counter, so a null band reported p = 1/(N+1) - and NaN-ed the max-stat threshold, so every corrected test came back False.`

**Deliberately omitted**

- The `equivalence_test` / `paired_equivalence_test` / `jt_trend_test` call sites — named as a count ("5 entry points"), not drawn, because five boxes would bury the two-branch shape.
- The parallel `validate()` hardening shipped in the same notebook entry — a different bug, hence a different figure.
- The permutation loop's FDR arm (`null_exceed`, `thr`, `searchsorted`) — the takeaway needs the FWER arm only.
- A real p-value spectrum plot — it would require an instrumented re-run and would push the code lines below 13 pt.
- The Cohen's-d-NaN and rank-biserial-zero contrast — the same integrity rule, but it belongs on the "undefined is not zero" figure, not here.

**Data / assets needed**

None — fully schematic; every label, line number and quantity above is verified in-repo (`src/raman/analysis/group_stats.py`, `src/raman/analysis/group_stats_panel.py:44`, `src/raman/analysis/correlation.py:27,72`, `src/raman/analysis/storage_qc.py:181,243`, `src/raman/analysis/test_group_stats.py:37,54`, `docs/planning/REVIEW_FINDINGS.md:3,98,159,167-168`, `docs/planning/ARCH_BACKLOG.md:399-400`, `configs/config.yaml:60`, `RESEARCH_NOTEBOOK.md:4930-4975`). The presenter must confirm exactly two things: (1) the locator stage index `S17 · RE-JOIN` against F19's final 18-segment rail; (2) which N to speak aloud — the figure prints both the 5000 panel default and the 10000 API default rather than picking one. If a real dataset's dropped-cell count is wanted anywhere on the slide, it is `[PLACEHOLDER — presenter to supply]` and must be read off a real run's `n_a` / `n_b` (the permutation tests carry no `n_dropped` field).

**Prompt for a graphics AI**

Draw a flat 16:9 slide, 13.333 × 7.5 in, white `#FFFFFF`, Inter type, JetBrains Mono for code, nothing below 13 pt, no shadows or gradients. Title top-left in dark slate `#1F2937`: "One NaN pixel manufactured a significant band - and switched the FWER correction off"; "F96" and "PROBLEMS" top-right in grey `#5B6572`. Left panel (two thirds width), four stacked rows. Row 1: a 5×12 grid of pale grey `#DDE1E7` squares with one square filled crimson `#C0392B` labelled "NaN", a small amber-outlined `#E8B10A` cell blob above it with a green `#17A81A` dot and broken green sparkline, then a black arrow into a crimson-outlined box reading "obs[w] = NaN". Two arrows fork down into Row 2 and Row 3, each a light `#F5F7FA` band with a 4 px crimson left bar. Row 2: "BRANCH 1 — A BAND IS MANUFACTURED", mono "count_ge += d >= abs_obs", arrow labelled "NaN ≥ x is False — the counter never increments", then "p_raw = 1 / (N + 1)" and a crimson-outlined chip "REPORTED: HIGHLY SIGNIFICANT". Row 3: "BRANCH 2 — THE CORRECTION SWITCHES OFF", mono "null_max[i] = d.max()", "every corrected test evaluates False", chip "FWER CONTROL INERT FOR THE RUN". Row 4: a teal-bordered `#0F766E` band with a white-check teal badge "FIXED" and mono "finite = np.isfinite(spectra).all(axis=1)", two teal arrows rising into Rows 2 and 3. Right panel: a card "Three ways a permutation p-value could lie" with three rows — one teal CLOSED, two crimson-outlined OPEN. Bottom: a 3 px crimson rule and the takeaway sentence.

---

### F97 — Reproducible by luck vs by construction: the unseeded PCA behind an exported cluster label

**Section:** Problems · **Priority:** deep · **Type:** causal chain (spectra -> unseeded PCA -> coords -> seeded KMeans -> cluster label in results.csv) with a measured-drift annotation and a small why-a-tiny-fixture-hides-it inset

**Why this figure exists**

Every audience for this deck has one silent question about the exported per-cell tables: *if I re-run this, do I get the same numbers?* The honest answer for a period of this project was "yes, but only because we got lucky" — the `PCA` that produces the Results embedding was constructed with no `random_state` while the module docstring asserted the snapshot was "deterministic (PCA + KMeans `random_state=42`)". Only KMeans was seeded, and its input was already random. Without this figure the talk either over-claims reproducibility or waves at it; with it, the presenter can state exactly what is guaranteed (seeded solver, one machine), what is not (≈1e-15 BLAS reduction order across machines), and how the defect was correctly attributed rather than blamed on the refactor that surfaced it. It also carries the sharpest testing lesson in the repo — a small test fixture would have passed with the bug present — which is the reason the suite fixture is deliberately large.

**The one takeaway**

*An unseeded randomized-SVD PCA fed a seeded k-means, so the exported per-cell cluster label was stable only by luck; seeding both sites made it reproducible by construction, and the residual ≈1e-15 is BLAS reduction order, not randomness.*

**What it must show**

- **Node 1 — the input.** `art["spectra"]`, **2,051 cells × 1,024 wavenumbers** (the real session's shape, quoted verbatim in `src/raman/analysis/results_snapshot.py:9-14`). Read as float64 by `compute_snapshot` (`results_snapshot.py:43`).
- **Node 2 — the defect site.** `PCA(n_components=10)` with **no `random_state`**. Cause line: sklearn's `svd_solver='auto'` selects a **randomized truncated SVD** once the component count is small relative to the matrix, and that solver draws from the **global RNG** (`results_snapshot.py:10-12, 72-73`; RESEARCH_NOTEBOOK.md:6369-6371).
- **Node 3 — the drift, measured.** Identical code on identical input moved PC1/PC2 by up to **6.2 × 10⁻¹⁵ absolute**, worst relative deviation **2.4 × 10⁻¹⁰** (RESEARCH_NOTEBOOK.md:7032-7033). Only `pca` and `pca_var` differed; `band_a`, `band_b`, `area`, `ids`, `group` and `cluster_kmeans3` were bit-identical (NOTEBOOK:7034-7036).
- **Node 4 — the site that was already seeded.** `KMeans(n_clusters=3, random_state=42, n_init=10).fit_predict(coords)` (`results_snapshot.py:81`). The point: seeding KMeans alone never made the label reproducible, because its input was random.
- **Node 5 — the exported artifact.** The Results CSV. **CORRECTION to the source card:** the snapshot *dict key* is `cluster_kmeans3`, but the **CSV column header is `kmeans3_cluster`** (`results_snapshot.py:111`), alongside `PC1`, `PC2` (`:109`). Full column order: `cell_id, band_a_mean, band_b_mean, <area_label>, group, PC1, PC2, kmeans3_cluster` (`results_snapshot.py:100-112`).
- **The fix, as one line of literal code.** `ANALYSIS_SEED = 42` — `src/raman/core/analysis_seed.py:24`; consumed at `results_snapshot.py:74` (PCA) and `:81` (KMeans). **CORRECTION:** the second, live-Results PCA site named in the 2026-07-10 notebook entry as `napari_explorer.py:1011` has since moved — it is now `src/raman/analysis/clustering_panel.py:320` (PCA) and `:180` (KMeans), both seeded from the same constant. An AST guard (`src/test_analysis_seed.py`) fails if any estimator is seeded with a bare literal.
- **The fixture inset.** `_N_CELLS, _N_WN = 600, 120` (`src/raman/analysis/test_results_snapshot.py:129`, with the in-file comment `> 500 rows and 10 comps << 0.8*min(shape) => randomized solver`), plus the guard-the-guard `test_the_fixture_is_large_enough_to_use_the_randomized_solver` (`:160-171`) which asserts two **unseeded** `PCA(n_components=10)` fits on that exact matrix are *not* equal.
- **The blind-golden note.** The GUI golden pins `cluster_kmeans3` and its hash was **unchanged** by seeding — on this dataset the unseeded code happened to land on the same labels (NOTEBOOK:6389-6391).
- **The open follow-on.** `cluster_kmeans3` is **recomputed** on every Results build/reload rather than persisted, so a boundary cell's integer label can still flip cross-machine (`docs/planning/REVIEW_FINDINGS.md`, "Exported cluster_kmeans3 is recomputed on every Results reload").

**Layout**

Two rows. **Row 1 (y 1.30–3.65 in, full live width 12.23 in, ~48 % of the body):** a left-to-right five-node causal chain. Five boxes, each **1.95 in wide × 1.05 in tall**, tops at y = 1.95, separated by four **0.62 in** arrow gaps: `spectra` → `PCA` → `coords` → `KMeans` → `results.csv`. Each box is `PANEL` fill, 1 px `RULE` border, name in LABEL mono on line 1, one ANNOTATION line beneath. Arrows are **dataflow** arrows (2 px solid `INK-2`, open 30° V-head) with the payload name in ANNOTATION mono riding each: `spectra (2,051 × 1,024)`, `coords (n × 10)`, `labels (int, 0–2)`, `write`. Above box 2 (y 1.30–1.85) sits the **problem badge**; directly under box 2 (y 3.10–3.40) sits the **fix chip**. Under box 3 (y 3.10–3.62) sits the two-line drift annotation. Under box 5 sits the open-item badge.

**Row 2 (y 3.95–6.35 in, ~42 %).** **Panel B**, cols 1–6 (x 0.55–6.57): *"Why a small fixture would have passed."* Two stacked mini-rows sharing one vertical `RULE` divider. Top row: a small 3 × 4 grid glyph labelled `small fixture` → arrow → `exact SVD solver` → arrow → verdict chip `TEST PASSES — with the bug present`, drawn as the OPEN badge (PANEL fill, 1.5 px `PROBLEM` outline). Bottom row: a dense 600 × 120 block glyph (drawn as a filled `NEUTRAL-2` rectangle with a `600 × 120` dimension line, unit `(n rows) × (n columns)`) → arrow → `randomized SVD solver` → arrow → verdict chip `TEST FAILS — the bug is detectable`, drawn as the **fix badge** with `GUARD`. One mono line beneath: `_N_CELLS, _N_WN = 600, 120`.

**Panel C**, cols 7–12 (x 6.79–12.78, y 3.95–5.83): *"How it was attributed."* Three left-aligned rows, each a 0.34 in tall strip with a 3 px left accent bar, stacked with 0.16 in gaps: (1) accent `SOFTWARE` — `Refactor: save-session closure → method`; (2) accent `PROBLEM` — `Before/after fingerprint MISMATCHED — pca, pca_var only`; (3) accent `FIX` — `Control: re-ran the UNCHANGED tree → same fields differed`. A single **causality arrow** (2 px solid `INK`, filled triangular head) runs down the left edge from row 2 to row 3 with the verb phrase `so the refactor was exonerated` beside it.

**Locator inset**, bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y = 6.45: standard 18-segment rail, the **RE-JOIN** stage that produces the Results snapshot filled `SOFTWARE` with a 1 px `INK` outline. Caption `S17 · RE-JOIN` — *take the exact stage index from F19's master rail; the phase name is the binding part.*

Reading order: chain left→right, then Panel B, then Panel C.

**Color & style application**

- `RAMAN-532` `#17A81A` — **only** the spectrum sparkline motif (§6.4) drawn inside node 1, and the payload label `spectra`. Nothing downstream is green; PCA scores are not a Raman axis.
- `PROBLEM` `#C0392B` — the problem badge on node 2 (`!` + `PCA constructed with no random_state`), the `PROBLEM`-outlined OPEN badge under node 5 (golden blind), the OPEN verdict chip in Panel B's top row, and the accent bar on Panel C row 2. Never a data fill.
- `FIX` `#0F766E` — the fix chip under node 2 (`✓ FIXED`), the `GUARD` badge in Panel B's bottom row, the accent bar on Panel C row 3.
- `SOFTWARE` `#46618C` — node boxes' 4 px left accent bars (all five are pure, Qt-free analysis code), Panel C row 1 accent, and the active locator segment.
- `NEUTRAL-1..3` `#DDE1E7` / `#BFC6CF` / `#98A1AC` — the two matrix glyphs in Panel B (small vs 600 × 120), by **value order only**, never hue.
- `INK` `#1F2937` titles/box names; `INK-2` `#5B6572` all annotation, units, payload labels, dimension lines; `PANEL` `#F5F7FA` box fills; `RULE` `#C7CDD6` hairlines.
- Motifs reused: spectrum sparkline (§6.4), problem badge (§6.8), fix badge + OPEN variant (§6.9), architecture-layer accent bar (§6.11), dataflow vs causality arrow (§6.7). Type: literal machine strings (`ANALYSIS_SEED = 42`, `kmeans3_cluster`, `_N_CELLS, _N_WN = 600, 120`) in **JetBrains Mono**; everything else Inter.
- Takeaway strip left rule in `FIX` `#0F766E` (the figure resolves to a fix).

**Annotations & callouts**

- Title: `Reproducible by luck vs by construction: the unseeded PCA behind an exported cluster label`
- Section tag / ID: `PROBLEMS` · `F97`
- Node 1: `art["spectra"]` / `2,051 cells × 1,024 wavenumbers`
- Node 2: `PCA(n_components=10)` / `svd_solver='auto' → randomized SVD → draws from the global RNG`
- Node 3: `coords` / `PC1, PC2 (unitless)`
- Node 4: `KMeans(n_clusters=3, random_state=42, n_init=10)` / `seeded — but its INPUT was random`
- Node 5: `results.csv` / `column kmeans3_cluster (integer, 0–2) + PC1, PC2`
- Problem badge: `! PCA constructed with no random_state`
- Fix chip: `✓ FIXED  ANALYSIS_SEED = 42 — analysis_seed.py:24 → results_snapshot.py:74 (PCA) · :81 (KMeans)`
- Drift annotation under node 3: `Identical code, identical input: |Δ PC1,PC2| ≤ 6.2 × 10⁻¹⁵ (unitless); worst relative 2.4 × 10⁻¹⁰` / `Residual ≈ 1e-15 after seeding = BLAS reduction order, not the RNG — stable on a machine, not guaranteed across machines`
- Under node 5, OPEN badge: `OPEN  kmeans3_cluster is recomputed on every Results reload, not persisted`
- Under node 5, second line: `GUI golden pinned this column and its hash was UNCHANGED by seeding — the same labels by luck`
- Panel B head: `Why a small fixture would have passed`
- Panel B rows: `small fixture → exact SVD solver → TEST PASSES (bug present)` · `600 × 120 → randomized SVD solver → TEST FAILS (bug detectable)` · mono footer `_N_CELLS, _N_WN = 600, 120`
- Panel C head: `How it was attributed`; rows as listed in Layout; verb phrase `so the refactor was exonerated`
- Takeaway strip: `Seeding both sites replaced a lucky label with a guaranteed one; the residual 1e-15 is BLAS, not randomness.`
- Locator caption: `S17 · RE-JOIN`

**Deliberately omitted**

- The scatter plot of PC1 vs PC2 itself — the figure is about how the label is produced, not what it shows.
- The three `except: pass` → `warning` conversions (real, same commit) — a second takeaway; they belong in speaker notes.
- Test counts (753 → 759 passed, GUI golden 27) — provenance, not argument.
- Every other seeded estimator (UMAP, t-SNE, shape clustering, field reconstruction) — one constant, one story.
- Wavenumber axis units and preprocessing chain on node 1 — covered by the pipeline figures; here the matrix is only a shape.

**Data / assets needed**

None — fully schematic and vector. Every number is already verified in the repo: `src/raman/analysis/results_snapshot.py:9-14, 72-82, 100-112`; `src/raman/core/analysis_seed.py:24`; `src/raman/analysis/test_results_snapshot.py:108-190`; `src/raman/analysis/clustering_panel.py:180, 320`; `src/test_analysis_seed.py`; `RESEARCH_NOTEBOOK.md:6357-6404` (the seeding entry) and `:7025-7060` (the measured-drift / control-re-run entry); `docs/planning/REVIEW_FINDINGS.md` (the recompute-on-reload follow-on). The presenter must supply only the **exact S-stage index** for the locator caption, taken from F19's master rail.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in light slide, Inter type, white `#FFFFFF` background, no shadows, no 3D, no gradients. Top-left title "Reproducible by luck vs by construction: the unseeded PCA behind an exported cluster label"; top-right "PROBLEMS" and "F97" in grey `#5B6572`. Across the upper half, five equal boxes (`#F5F7FA` fill, 1 px `#C7CDD6` border, 4 px left accent bar `#46618C`) joined by 2 px grey `#5B6572` open-headed arrows, labelled in order: `art["spectra"]` / "2,051 cells × 1,024 wavenumbers"; `PCA(n_components=10)` / "svd_solver='auto' → randomized SVD → draws from the global RNG"; "coords" / "PC1, PC2 (unitless)"; `KMeans(n_clusters=3, random_state=42, n_init=10)` / "seeded — but its INPUT was random"; `results.csv` / "column kmeans3_cluster (integer, 0–2)". Inside box one draw a small green `#17A81A` spectrum polyline. Above box two a crimson `#C0392B` rounded square with a white "!" and "PCA constructed with no random_state"; below box two a teal `#0F766E` chip with a white "✓" and "FIXED  ANALYSIS_SEED = 42". Under box three, grey annotation: "|Δ PC1,PC2| ≤ 6.2 × 10⁻¹⁵ (unitless); residual ≈1e-15 = BLAS reduction order". Lower left panel "Why a small fixture would have passed": a tiny grey `#BFC6CF` grid → "exact SVD solver" → crimson-outlined chip "TEST PASSES (bug present)"; below, a larger grey `#98A1AC` block marked "600 × 120" → "randomized SVD solver" → teal chip "GUARD — TEST FAILS". Lower right panel "How it was attributed": three stacked strips with left bars `#46618C`, `#C0392B`, `#0F766E`. Bottom strip: teal 3 px rule plus the sentence "Seeding both sites replaced a lucky label with a guaranteed one; the residual 1e-15 is BLAS, not randomness."

---

### F98 — Two cache keys that lied: 512 bytes of a 33.8 MB matrix, and a recycled memory address

**Section:** Problems · **Priority:** supporting · **Type:** paired schematic: the 512-byte window drawn against a full spectra matrix with two colliding matrices, over a memory-address reuse timeline

**Why this figure exists**

The audience has just been shown UMAP/t-SNE plots and cell-geometry overlays, and the question forming is "how do you know that picture came from the data you say it did?" Caches are the one part of a desktop analysis app a scientist never sees and never audits, and both defects here produced no error, no warning, and a completely plausible figure — a real embedding, just of the wrong matrix. Without this slide, the later claim that the pipeline is auditable rests on assertion; with it, the claim is backed by two failures that were confirmed by construction rather than reasoned about. It also sets up the general fix pattern reused elsewhere in the deck: when a key lies, you do not tune the key, you change what it is *derived from*.

**The one takeaway**

*Both keys could stay byte-identical while the underlying data changed — so the app served a real figure computed from data that was not on screen, silently.*

**What it must show**

- Panel A: two spectra matrices, same shape, differing in every cell after the first few, collapsing onto **one** cache key. Verified: old key was `md5(shape + spec.tobytes()[:512])` (`RESEARCH_NOTEBOOK.md:7126`); full key format `f"{method}__{params}__{data_fingerprint(spec)}"` (`src/raman/analysis/embedding_cache.py:87`).
- The literal colliding key string, exactly: `umap__n_neighbors=15_min_dist=0.1__2f7711d9ab1554e6` (`RESEARCH_NOTEBOOK.md:7132`).
- The hashed window drawn to scale against the matrix: **512 B = 128 float32 values = the leading wavenumbers of cell 0 only**, i.e. **0.0015 %** of a real **5,277 cells × 1,600 wavenumbers, float32, 33.8 MB** session (`embedding_cache.py:55–65`; `RESEARCH_NOTEBOOK.md:7126–7128`).
- The realistic trigger, named on the graphic: re-merging a banded acquisition whose band 1 was unchanged and later bands re-acquired — same cell count, same first cell, different spectra (`RESEARCH_NOTEBOOK.md:7134–7135`).
- Panel A fix, with its refuted excuse: v2 key hashes **dtype + shape + every byte** via a zero-copy `memoryview`, carries scheme tag `v2` so v1 keys are unmatchable and are evicted on the next write (`embedding_cache.py:35, 71–76, 155–157`). Cost of the "too slow" alternative measured at **7.7 ms** SHA-256 over the full 33.8 MB, against the **5–30 s** UMAP fit the cache exists to skip (`embedding_cache.py:64–65`).
- Panel B: an event-ordered lane where one memory address is occupied first by labels mask A, then by mask B, and the memo keyed on `id(labels)` returns mask A's fingerprint for mask B (`src/raman/analysis/build_recipe.py:210–221`; `RESEARCH_NOTEBOOK.md:271–275`).
- Panel B trigger and consequence: a cell draw/redraw/delete replaces `st['labels']` with a fresh mask but triggers **no** explicit rebuild — the rebuild is deferred to the Explore-entry comparer, which then skips it, so the figure shows **pre-edit cell geometry** (`build_recipe.py:213–218`).
- Panel B fix: the memo holds a **strong reference** to the hashed array and validates with `is`, never `id()`; at most one mask retained (`build_recipe.py:222–228` — the live line is `if cache is not None and cache[0] is labels:`).
- One load-bearing footnote: `labels_fingerprint` is the **only geometry-sensitive term in the band signature** (`build_recipe.py:220–221`).
- Consequence ledger line (verified, must appear): UMAP / t-SNE figures from a re-merged session should be regenerated; permutation tests, per-wavenumber statistics and WITec exports never consulted this cache (`RESEARCH_NOTEBOOK.md:7155–7161`).
- Locator inset stage number is **[PLACEHOLDER — presenter to supply]**; the phase is `MODEL` (both defects sit in the downstream analysis/embedding stage, not in acquisition).

**Layout**

Standard 13.333 × 7.5 in canvas. TITLE band top-left; `F98` in ANNOTATION mono top-right above the section tag `PROBLEMS`.

Body 1.30 → 5.95 in, two full-width stacked panels, reading order A then B.

**Panel A — y 1.30 → 3.75 in (2.45 in tall, ≈47 % of body).** Panel label `A` outside top-left. Inside, left 55 % of the width: two identical-shape matrix blocks side by side, each 2.1 in wide × 1.5 in tall, 0.30 in apart, drawn as a stack of ~14 horizontal row-bars (rows = cells, x within a row = wavenumber, increasing left→right). In **both** blocks the top row is `NEUTRAL-1` and carries a small green spectrum sparkline; in the left block all remaining rows are `NEUTRAL-1`, in the right block all remaining rows are `NEUTRAL-3`. A `PROBLEM` 1.5 px bracket sits over the leftmost ~8 % of the top row of each block, with a dimension line beneath reading the 512 B / 128 values / 0.0015 % annotation. Right 45 %: two 2 px `INK-2` dataflow arrows, one from each block, converging into a single mono key chip (`PANEL` fill, 1 px `RULE`, 3.6 in wide) holding the literal key string; a `PROBLEM` problem badge sits at the chip's top-left. A `FIX` chip sits at the panel's bottom-right corner.

**Panel B — y 4.01 → 5.95 in (1.94 in tall, ≈38 % of body).** Panel label `B` outside top-left. A single horizontal lane 8.4 in wide × 0.42 in tall (`PANEL` fill, 1 px `RULE`), captioned at its left edge `one memory address` in mono. Four tick positions along it, spaced evenly, with an ANNOTATION axis caption beneath: `Event order (not to scale)`. Position 1: a `NEUTRAL-3` block labelled `mask A`, with a small amber cell glyph above it (original outline). Position 2: the same slot empty (`BLANK` motif — no fill, dashed `INK-2` outline), labelled `freed`. Position 3: a `NEUTRAL-1` block in the identical slot labelled `mask B`, with a second amber cell glyph above it whose outline is visibly redrawn. Position 4: nothing in the lane. Below the lane, a memo box (0.30 in tall, `PANEL` fill) spanning positions 1–4 shows one stored pair in mono. From position 4 a 2 px `PROBLEM` dashed arrow with a `✕` at its midpoint rises back into the lane's position-1 block, labelled with the false-hit text. A `FIX` chip closes the panel at bottom-right, and the load-bearing footnote runs in ANNOTATION under the memo box.

**Consequence line — y ≈ 6.05 in**, single ANNOTATION line, left margin, max width 9.4 in (stops clear of the locator inset).

**LOCATOR INSET** bottom-right per spec, 2.60 × 0.52 in, MODEL phase group active.

**TAKEAWAY strip** from y = 6.65 in, 3 px `PROBLEM` left rule.

**Color & style application**

- `PROBLEM` `#C0392B` — the 512-byte window bracket, the collision problem badge, the struck-out false-hit arrow with its `✕`, the takeaway rule. Confined to badges and struck-through paths only, never a sibling shape of a green object (deuteranopia rule).
- `FIX` `#0F766E` — the two fix chips only, each a filled rounded chip with a white `✓` and the word `FIXED`.
- `RAMAN-532` `#17A81A` — 1.5 px border on both matrix blocks and the two spectrum sparklines inside row 0. This is the licensed use: the blocks *are* Raman spectra.
- `CELL-EDGE` `#E8B10A` — the two cell glyphs in panel B, 2 px closed outlines, `BF` fill `#E9EBEE`. Nothing else is amber.
- `NEUTRAL-1` `#DDE1E7` vs `NEUTRAL-3` `#98A1AC` — unchanged vs changed rows in panel A, and `mask A` vs `mask B` in panel B. Value order only, no hue; every instance also directly labelled.
- `INK` `#1F2937` type and axis, `INK-2` `#5B6572` annotation, units, dimension lines and dataflow arrows, `RULE` `#C7CDD6` hairlines, `PANEL` `#F5F7FA` panel and chip fill, `PAPER` `#FFFFFF` canvas.
- `SOFTWARE` `#46618C` — locator active segments only.
- Motifs reused: spectrum sparkline (§6.4), cell glyph (§6.1), problem badge (§6.8), fix badge (§6.9), dataflow arrow and struck-out forbidden path (§6.7), `BLANK` empty-slot encoding (§2.2).
- Type: Inter throughout; JetBrains Mono at the same pt size for `embedding_cache.py`, `build_recipe.py`, the cache key string, `id(labels)`, `is`, `st['labels']`.

**Annotations & callouts**

- Title: `Two cache keys that lied: 512 bytes of a 33.8 MB matrix, and a recycled memory address`
- Panel A head: `A · The key looked at the first cell only`
- Above the matrix pair: `spectra matrix — 5,277 cells × 1,600 wavenumbers, float32 (33.8 MB)`
- Left block: `Matrix 1 — original merge`
- Right block: `Matrix 2 — band 1 unchanged, later bands re-acquired`
- Bracket dimension line: `hashed: 512 B = 128 float32 values (0.0015 % of the matrix)`
- Changed-rows label (right block): `every later cell differs`
- Key chip (mono): `umap__n_neighbors=15_min_dist=0.1__2f7711d9ab1554e6`
- Under the chip: `one key, two matrices — byte-identical. Confirmed by construction, not inferred.`
- Panel A problem badge: `! Cache hit returns a UMAP fit on other spectra`
- Panel A fix chip: `✓ FIXED — v2 key hashes dtype + shape + every byte; 7.7 ms vs the 5–30 s UMAP fit it skips (embedding_cache.py)`
- Panel B head: `B · The memo key was an address CPython is free to recycle`
- Lane caption (mono): `one memory address`
- Axis caption: `Event order (not to scale)`
- Position labels: `1 · mask A hashed` · `2 · outline redrawn → mask A freed, no rebuild triggered` · `3 · obmalloc reuses the address for mask B` · `4 · Explore entry asks for the fingerprint`
- Memo box (mono): `memo: { id(labels) → sha256 fingerprint }`
- False-hit arrow: `✕ memo hits on the address — returns mask A's fingerprint; rebuild skipped, figure shows pre-edit cell geometry`
- Panel B footnote: `labels_fingerprint is the only geometry-sensitive term in the band signature.`
- Panel B fix chip: `✓ FIXED — memo holds a strong reference and validates with \`is\`, never id() (build_recipe.py)`
- Consequence line: `Consequence: UMAP / t-SNE figures from a re-merged session should be regenerated. Permutation tests, per-wavenumber statistics and WITec exports never consulted this cache.`
- Locator caption: `S[PLACEHOLDER — presenter to supply] · MODEL`
- Takeaway strip: `Both keys could stay byte-identical while the data changed — so the app served a real figure computed from data that was not on screen, with no error.`

**Deliberately omitted**

- The follow-on per-session cache-file rename (`results_embeddings_cache_<session_key>.npz`) — a hygiene fix, not the key defect, and it would add a third story.
- The 23-field `BuildRecipe` and its AST/symtable purity guard — a different figure's subject; naming it here dilutes the two-key claim.
- Mutation-testing detail (which test goes red on which revert) — belongs in speaker notes.
- The old 3 × 4 / 96-byte fixture that sat inside the window — a strong point, but it needs its own panel to land.
- npz merge/eviction semantics and the `_CACHE_LOCK` threading rules — implementation, not takeaway.

**Data / assets needed**

None — fully schematic. Every number and string on the figure is already verified in the repo: `src/raman/analysis/embedding_cache.py` (lines 35, 55–65, 71–76, 87, 155–157), `src/raman/analysis/build_recipe.py` (lines 161–165, 210–228), and `RESEARCH_NOTEBOOK.md` (2026-07-10 entry, lines 7117–7180; 2026-07-20 entry, lines 269–281). The only presenter input required is the F19 master-workflow stage number for the locator caption.

**Prompt for a graphics AI**

Draw a flat, 13.333 × 7.5 in light-background (`#FFFFFF`) schematic in Inter, two stacked full-width panels on `#F5F7FA` fills with 1 px `#C7CDD6` borders, no shadows or 3D. Panel A, top, headed "A · The key looked at the first cell only": two identical-size matrix blocks made of horizontal row-bars, each bordered 1.5 px `#17A81A`, labelled "Matrix 1 — original merge" and "Matrix 2 — band 1 unchanged, later bands re-acquired"; the top row of each is light grey `#DDE1E7` with a small green sparkline, the remaining rows are `#DDE1E7` on the left block and `#98A1AC` on the right. A crimson `#C0392B` bracket covers only the leftmost 8 % of each top row, annotated "hashed: 512 B = 128 float32 values (0.0015 % of the matrix)". Two grey `#5B6572` arrows converge from both blocks into one monospace chip reading `umap__n_neighbors=15_min_dist=0.1__2f7711d9ab1554e6`, captioned "one key, two matrices — byte-identical". Panel B, below, headed "B · The memo key was an address CPython is free to recycle": one horizontal lane labelled "one memory address" holding, at successive positions, a `#98A1AC` block "mask A", an empty dashed slot "freed", and a `#DDE1E7` block "mask B", each with a small amber `#E8B10A` cell outline above; a monospace memo box below reads `memo: { id(labels) → sha256 fingerprint }`; a dashed crimson arrow with an ✕ points back to mask A, labelled "returns mask A's fingerprint; rebuild skipped". Add one teal `#0F766E` ✓ FIXED chip per panel.

---

### F99 — The label is the bottleneck: the fluorescence readout is partly sample tilt

**Section:** Problems · **Priority:** supporting · **Type:** two-panel: FL brightness vs measured focal-Z scatter with the fitted tilt plane, beside a log-scale FL histogram showing the single population with a tail and a ghosted 'what a dead control would add'

**Why this figure exists**

Every Raman→stain model in this platform is scored against a fluorescence number, so the ceiling on model performance is set by how good that number is — and this deck has already claimed a modest but real live/dead result (ρ ≈ 0.42 continuous, AUC ≈ 0.69). The first reviewer question is therefore "is your label trustworthy?", and the honest answer has two halves that must be delivered together: the flat-field correction is genuinely validated (two independent illumination estimators agree at Spearman 0.96; background CV falls 0.51 → 0.26), *and* the field it removes tracks the sample's measured focal height at Pearson 0.92 — so the correction is absorbing a sample-tilt/defocus term, not pure optics. Without this slide the correction looks like an unexamined preprocessing step that silently reshuffles ~⅔ of the top-k "dead" set, and the missing killed-cell control looks like an oversight rather than a named, scheduled next experiment. It also discharges an obligation the notebook explicitly records: the methods section must state that the flat-field correction absorbs a focal-Z term.

**The one takeaway**

*The flat-field correction is real and validated — but what it removes is largely sample tilt, and the stain distribution it cleans up is still one population with a tail, so the label, not the Raman, is the current bottleneck.*

**What it must show**

Panel A — the tilt finding (all from `RESEARCH_NOTEBOOK.md` entry **2026-07-15 "Flat-field FL correction validated…"** lines ~4129–4161, and `data/targeting/flatfield_sanity/FIGURES.md` Fig 2; regenerated by `data/targeting/flatfield_sanity/make_figures.py`):

- Scatter of **n = 40 session landmarks**, one dot each. x = **`Landmark focal Z (µm)`**, y = **`Local illumination field at landmark (normalised, mean = 1)`**.
- **CORRECTION to the source brief — say "illumination field", not "FL brightness".** The plotted y is the *estimated background illumination field* sampled at each landmark (`fl_channels.estimate_flatfield(method="local")["map"]`), not a per-cell FL value. The r = 0.92 is `corr(field, focal-Z)`.
- Correlation annotation must carry **both** coefficients, as the source does: **`Pearson r = 0.92 · Spearman 0.81 · n = 40 landmarks`**. Spearman is the weaker of the two because the relation is monotonic only above ≈ 15 µm.
- Inset (small, inside Panel A): the **fitted focal-Z plane** across the mosaic with the 40 landmarks overplotted — `R² = 1.00`, tilt **6.67 µm per 1000 px**, almost entirely along X, spanning **0–80 µm** high-to-low across the field. Colourbar `Focal Z (µm)`, ticks `0` and `80`.
- A validation chip carrying the three validated numbers: **`two independent illumination models agree: Spearman 0.96 / Pearson 0.93`**, **`field vs cell density = −0.10 (not cell contamination)`**, **`background CV 0.51 → 0.26`**.
- Axis limits: x `0` to `80` µm (verified span). y limits **[PLACEHOLDER — presenter to supply]** — the exact landmark-field min/max is not recorded; the per-cell divisor 5–95 % range is `0.71–1.52`, so `0.6–1.6` is a defensible frame once the presenter reads the real values off the regenerated figure.

Panel B — the distribution (from `RESEARCH_NOTEBOOK.md` entry **2026-07-03 "FL viability tools…"** lines ~10826–10878 and **2026-07-02** lines ~10882–10942):

- A **20-bin log₁₀ histogram** of per-cell corrected fluorescence — 20 bins is the app's own binning (`explore_window.py:836–839`). x = **`Per-cell fluorescence (flat-field-corrected outline mean, camera counts, log₁₀)`**, y = **`Cell count (n cells)`**.
- Shape to draw: **one population with a long bright tail — no bimodal shoulder.** This is the recorded conclusion, verbatim in substance: "the dead population remains a continuous bright tail, not a bimodal shoulder".
- A ghosted overlay: **what a killed-cell control would be expected to add** — a second, separated mode in the tail. This is by definition not measured and must carry `SCHEMATIC — NOT MEASURED`.
- Saturation marker at **`65 535`** (16-bit ceiling) — the brightest cells clip; flagged as a data-quality issue with the fix "lower exposure/gain".
- The cause line: **`live-vs-background contrast ≈ 1.2× · no dead-cell control imaged`**.
- Tick values on both axes: **[PLACEHOLDER — presenter to supply]** except the `65 535` ceiling. Do not invent counts or intensity decades.

Shared consequence line (spans both panels):

- **`Correction rescales cells ±30–50 % by position · raw vs corrected ρ = 0.44 · ~⅔ of the top-k "dead" set changes membership · not a size effect (corr with cell area = −0.09)`**.

Two further **CORRECTIONS to the supplied key facts**, both verified in code today:

1. The source material says the **local** flat-field method is the app default. It is not, since 2026-07-17: `targeting_window.py:1970–1971` adds **`"Smooth Polynomial"` first (the default)** and `"Local Patchy"` second, and `targeting_segmentation.py:426–443` raises a warning dialog before Local Patchy is applied, reverting to Smooth Polynomial if declined. The validated S21 numbers above were computed with the **local** field (polynomial as the independent comparator). Only the pure function keeps `method="local"` as its signature default (`fl_channels.py:357`).
2. The source material implies a **log fluorescence axis** exists in the Explore tab. It was removed at operator request — `explore_window.py:504–512`: "the axis is always linear", with `_fl_log_x`/`_fl_log_y` left as constant-`False` predicates. Panel B's log axis must therefore be rendered **offline in matplotlib from the exported per-cell values**, not screenshotted from the app.

**Layout**

13.333 × 7.5 in, 12-column grid, **7 + 5 split**.

- **TITLE band** (y 0.45–1.20 in): title at left margin, one line, TITLE 28 pt. Right-aligned section tag `PROBLEMS` in ANNOTATION caps, `INK-2`. `F99` in ANNOTATION mono above it, top-right.
- **Panel A** — columns 1–7 (x 0.55 → 6.31 in), y 1.30 → 6.10 in. ≈ 48 % of body area.
  - Scatter occupies the panel's lower-left ~70 %: x axis `Landmark focal Z (µm)` running 0 → 80, five ticks `0 · 20 · 40 · 60 · 80`; y axis `Local illumination field at landmark (normalised, mean = 1)`, four ticks. Left and bottom spines only. No gridlines.
  - 40 filled dots, ≈ 0.09 in diameter. A single straight trend line through them, 1.5 px, solid — a reading aid only, labelled as such.
  - Correlation annotation sits inside the plot area, upper-left of the point cloud, two lines.
  - **Inset**, 1.75 × 1.15 in, pinned to Panel A's **top-right corner** inside the inner padding: the focal-Z plane as a smooth cividis field filling a rectangle with the mosaic's aspect, 40 small white-edged dots at the landmark pixel positions, a slim horizontal colourbar beneath with ticks `0` and `80` and label `Focal Z (µm)`. Inset caption above it, one line.
  - Validation chip: a single-line strip along the **bottom** of Panel A, inside the padding.
- **Panel B** — columns 8–12 (x 6.61 → 12.78 in), y 1.30 → 6.10 in. ≈ 34 % of body area.
  - Histogram fills the panel: x axis log₁₀, ticks as decade marks (values placeholder), y axis `Cell count (n cells)`. 20 bars, single unimodal mass at the left with a thinning right tail — the tallest bar roughly one third of the way from the left, tail extending to the right edge.
  - Ghost second mode: an unfilled dashed outline of a smaller hump sitting **in and beyond the tail**, at the right, overlapping the last four or five bars. `SCHEMATIC — NOT MEASURED` set immediately beneath it.
  - Saturation: a vertical dotted hairline at the far right with the `65 535` label rotated to read horizontally in the margin above.
  - Cause line: one ANNOTATION line along the panel's bottom inside padding.
- **Consequence line** — full live width, y ≈ 6.14–6.34 in, single ANNOTATION line, preceded by a problem badge at its left.
- **LOCATOR INSET** — bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at y 6.55 in. 18-segment rail, phases `BENCH · REGISTER · PLAN · ACQUIRE · RE-JOIN · MODEL`. Active run = the **REGISTER** phase stages (fluorescence load → per-cell readout → flat-field correction happens there). Caption `S## · REGISTER` — take the exact stage numbers from F19; do not guess them.
- **TAKEAWAY strip** — full width, y 6.65 → 7.10 in, 3 px left rule, HEAD 20 pt weight 600.

Reading order: Panel A (the cause) → Panel B (the consequence for the label) → consequence line → takeaway.

**Color & style application**

- `PANEL` `#F5F7FA` fill with a 1 px `RULE` `#C7CDD6` border on both panels. No shadow, no rounded card.
- **`FL1` `#2E74D9`** — the only saturated hue on data marks, and it is correct here twice over: the 40 landmark dots (filled disks, fluorescence brightness) and the histogram bars (per-cell fluorescence). Fixable Blue is a real ~450 nm emitter, so blue is the honest colour.
- **`BLANK`** (no fill, `#5B6572` dashed 1.5 px outline, dash `4,3`) — the ghosted "what a killed-cell control would add" hump. Emptiness *is* the encoding for a control that has not been run; this is the exact semantic the token exists for. Redundant encoding: dashed + unfilled + the words `SCHEMATIC — NOT MEASURED`.
- **cividis** — the focal-Z plane inset only. It is a real continuous variable (µm), it is in the permitted sequential set, and it matches what `make_figures.py:67` already renders. Colourbar mandatory, with units.
- **`FIX` `#0F766E`** — the validation chip only, drawn as a filled chip with a `✓` and words, per the motif rule. This is the "the correction is real" half of the takeaway.
- **`PROBLEM` `#C0392B`** — the problem badge (filled 0.26 in rounded square, white `!`) plus the consequence line's key phrase, and the 3 px left rule of the TAKEAWAY strip (the dominant semantic colour of a Problems figure). Note: `FIX` teal and `PROBLEM` crimson appear in one figure but never as two arms of one contrast — teal is a chip, crimson is a badge.
- **`INK` `#1F2937`** — axis lines, tick labels, panel letters `A` / `B`, takeaway text. **`INK-2` `#5B6572`** — units, annotation, the trend line, the saturation hairline, the inset caption, every placeholder string.
- **`RULE` `#C7CDD6`** — panel borders and the 1 px border around the raster inset so it does not float on the dark variant.
- Motifs reused: the **problem badge** (§6.8), the **fix badge** geometry for the validation chip (§6.9), the **locator rail** (§5).
- Type: Inter throughout; **JetBrains Mono** only for `fl_channels.estimate_flatfield`, `mosaic_cells.csv`, and `Save_Session_21_Date_7_7_26.zip` where they appear in provenance text.
- Grayscale/CB check: the only same-shape colour pair is the FL1 dots vs the cividis inset, which are separated by position and by a border. The ghost hump is distinguished by fill state, not hue. Passes.

**Annotations & callouts**

- Title: `The label is the bottleneck: the fluorescence readout is partly sample tilt`
- Panel A letter: `A` · Panel B letter: `B`
- Panel A heading: `The illumination field tracks the sample's focal height`
- Panel A x axis: `Landmark focal Z (µm)` · y axis: `Local illumination field at landmark (normalised, mean = 1)`
- Panel A in-plot annotation (two lines): `Pearson r = 0.92 · Spearman 0.81` / `n = 40 landmarks · the higher side is the brighter side`
- Trend-line label: `linear trend (reading aid, not a fitted model)`
- Inset caption: `Focal-Z plane fitted to the same 40 landmarks — R² = 1.00, 6.67 µm per 1000 px, 0–80 µm across the field`
- Inset colourbar label: `Focal Z (µm)`, ticks `0`, `80`
- Validation chip: `✓ VALIDATED  two illumination models agree ρ = 0.96 · field vs cell density −0.10 · background CV 0.51 → 0.26`
- Panel B heading: `The stain gives one population with a tail`
- Panel B x axis: `Per-cell fluorescence (flat-field-corrected outline mean, camera counts, log₁₀)` · y axis: `Cell count (n cells)`
- Panel B tick values: `[PLACEHOLDER — presenter to supply]`
- Ghost overlay label: `what a killed-cell control would add` + `SCHEMATIC — NOT MEASURED`
- Saturation marker: `65 535 — 16-bit ceiling; brightest cells clip`
- Panel B bottom line: `live-vs-background contrast ≈ 1.2× · no dead-cell control imaged · the gate is a judgement call`
- Consequence line (with problem badge): `! Correction rescales cells ±30–50 % by position · raw vs corrected ρ = 0.44 · ~⅔ of the top-k "dead" set changes membership · not a size effect (corr with cell area = −0.09)`
- Provenance, ANNOTATION `INK-2`, bottom-left above the takeaway strip: `Session 21 · 13 294 × 14 375 mosaic · 0.363 µm/px · "Live&Dead" channel · single batch`
- Locator caption: `S## · REGISTER`
- Takeaway strip: `Flat-field correction is validated — but what it removes is largely sample tilt, and the stain it cleans up is still one population with a tail.`

**Deliberately omitted**

- The raw-FL and cell-density image panels of the repo's Fig 1 — the validated numbers say it in one chip line, three micrographs would not.
- The earlier session's CV cascade (32.6 % → 15.6 % → ~4 %) — different session, different method, different units from `0.51 → 0.26`; showing both invites a false comparison.
- The Smooth-Polynomial-vs-Local-Patchy default change and its warning dialog — a real correction, but it belongs in the Software/Engineering section, not in the label-quality argument.
- The 24-well plate design rationale (Live/Dead columns 3/6 exist because H₂O₂ both senesces and kills) — that motivates the *next* experiment slide, not this one.
- The additive-vs-multiplicative decision and the divisor floor (≥ 0.2× mean) — method detail, speaker notes.

**Data / assets needed**

- **Panel A scatter + inset:** regenerate from `data/targeting/flatfield_sanity/make_figures.py` (needs `data/targeting/sessions/Save_Session_21_Date_7_7_26.zip`, ~1.6 GB, local-only — `data/` is not git-tracked). It prints the landmark focal-Z array and the field-at-landmark array and writes `fig2_illumination_vs_focalZ_S21.png`; the presenter should export the two arrays as CSV rather than tracing the PNG, so the redrawn panel is real vector data.
- **Panel A y-axis limits:** read the actual min/max of the field-at-landmark array from that run; until then the axis ticks are `[PLACEHOLDER — presenter to supply]`.
- **Panel B histogram:** the `fl` column of `mosaic_cells.csv` inside `Save_Session_21_Date_7_7_26.zip` (flat-field-corrected per-cell readout; `fl_raw` holds the uncorrected twin). Bin in log₁₀ with 20 bins to match the app. **Caveat the presenter must decide and state:** the "continuous bright tail, not bimodal" *conclusion* was recorded on the earlier pHDF Live/Dead imaging session (`HDF7_2D_26_*`, notebook 2026-07-03), not on Session 21 — either export Session 21 and let it speak for itself, or label the panel with the earlier session and mark its axes as that session's.
- **Ghost dead-control hump:** fully schematic; no data exists because the control has not been imaged. That absence is the point of the panel.
- Nothing needs a screenshot of the running app.

**Prompt for a graphics AI**

Draw a flat 16:9 slide (13.333 × 7.5 in), white `#FFFFFF`, Inter, no shadows or 3D. Top-left 28 pt `#1F2937` title "The label is the bottleneck: the fluorescence readout is partly sample tilt"; right-aligned `#5B6572` tags "F99" and "PROBLEMS". Two `#F5F7FA` panels, 1 px `#C7CDD6` borders, 7/5 split. Panel A (letter "A" outside top-left): 40 filled blue `#2E74D9` dots, x-axis "Landmark focal Z (µm)" ticked 0–80, y-axis "Local illumination field at landmark (normalised, mean = 1)", a thin grey trend line, in-plot text "Pearson r = 0.92 · Spearman 0.81 · n = 40 landmarks". Top-right inset: a smooth cividis rectangle (focal-Z plane) with 40 white-edged dots and a colourbar "Focal Z (µm)" ticked 0 and 80. Teal `#0F766E` chip along Panel A's bottom: "✓ VALIDATED two illumination models agree ρ = 0.96 · background CV 0.51 → 0.26". Panel B ("B"): a 20-bar blue `#2E74D9` histogram — one unimodal mass with a long right tail — x-axis "Per-cell fluorescence (log₁₀)", y-axis "Cell count (n cells)"; over the tail an unfilled dashed grey `#5B6572` hump labelled "what a killed-cell control would add" / "SCHEMATIC — NOT MEASURED". Below both, a crimson `#C0392B` "!" badge beside a grey line about ±30–50 % rescaling and ⅔ of the top-k "dead" set changing. Bottom: 3 px crimson rule, then the bold takeaway.

---

### F100 — Compositional closure: L2 normalization makes biomolecule scores move against each other

**Section:** Problems · **Priority:** deep · **Type:** three-part: the specific-vs-shared band partition on the wavenumber axis with the amide-I / lipid C=C collision highlighted, two protein-vs-lipid scatters with their measured r, and the ratio note

**Why this figure exists**

The audience is about to be told that a Raman spectrum can stand in for many stains, and the first thing a chemist in the room will want is a biomolecule axis — "show me protein, show me lipid". This figure is the measured reason that instinct is dangerous here. Every spectrum in the pipeline is L2-normalised (`src/raman/imaging/preprocess.py:235-239`), so any set of band scores computed from it lives under a sum-like constraint: one class rising mechanically depresses another with nothing underneath it changing. Without this slide, the deck's later chemical-prior and ML-feature work invites a reviewer — or a future version of the presenter — to re-derive "protein went up, so lipid went down" as biology. It also puts a real negative result and an explicit self-correction on the record, which is the strongest possible framing for the rest of the Problems section.

**The one takeaway**

*L2 puts the class scores under a sum constraint — shared bands make protein and lipid nearly one variable (r = +0.93), class-specific bands decouple them (r = −0.25), and only the lipid/protein ratio is provably immune.*

**What it must show**

All values below are verified against the repo unless flagged.

- The partition of the curated band table into class-specific and shared rows. Verified by parsing `src/raman/analysis/chem_priors/band_assignments.json` (41 rows total, content fingerprint `7caa5063…`) through the shared-row rule at `band_scores.py:39-49`: **protein-specific 14 bands · lipid-specific 9 · nucleic-acid-specific 8 · carbohydrate-specific 1 · shared (multi-class) 9**.
- The 9 shared rows, drawn as dropped: centres **850, 940, 1080, 1127, 1240, 1265, 1340, 1450, 2935 cm⁻¹**. The 1450 cm⁻¹ CH₂/CH₃ deformation row is literally labelled `"protein and lipid"` in the asset and is the canonical example in the docstring — "so a gate on one axis does not silently gate another" (`band_scores.py:39-49`).
- The irreducible collision, on the wavenumber axis: protein amide I at **1655 cm⁻¹ (range 1650–1680)** and **1670 cm⁻¹ (1660–1690)** overlapping the lipid unsaturated **cis C=C stretch at 1660 cm⁻¹ (1650–1670)**. All three are *class-specific*, so the D1 shared-row drop cannot remove this. Verified row-by-row in `band_assignments.json`.
- The structural, session-independent coupling: **kernel cosine overlap protein↔lipid = 0.1089**, read off `ScoreMatrix.overlap` rather than asserted (`band_scores.py`, `ScoreMatrix` / `score_matrix`; notebook entry **2026-07-22 — the kernel overlap must not depend on the instrument either**). ⚠ Supersedes the 0.251 recorded in the earlier entries — since 2026-07-22 the cosine is computed in closed form and is exact and grid-independent.
- The empirical per-cell correlations on real data, **n = 2044 cells**: all-bands control **r = +0.9275**; class-specific-only (shipped policy) **r = −0.2493** (`RESEARCH_NOTEBOOK.md:1255-1257`).
- The closure ledger from the paired nuclear-vs-cytoplasm control, 259 paired cells, in L2-normalised units: **Δ protein +0.001449 · Δ lipid +0.009486 · Δ nucleic acid −0.005435 · Σ = +0.0055** (`RESEARCH_NOTEBOOK.md:1273-1275, 1301-1302`; sum re-checked arithmetically). Protein survives permutation-FDR only, **not** max-statistic FWER (`RESEARCH_NOTEBOOK.md:1281-1284`).
- The withdrawn argument, kept visible: "the classes move in opposite directions, so it isn't closure" was struck on 2026-07-19 — L2 imposes a **sum constraint, not a common additive offset** (`RESEARCH_NOTEBOOK.md:1303-1305`).
- The closure-immune companion: **Δ(lipid/protein ratio) = +0.504, 95 % CI [+0.397, +0.611], rank-biserial +0.606, FWER-significant at α = 0.05, n = 258 paired cells** (7 points dropped for a non-positive protein denominator) (`RESEARCH_NOTEBOOK.md:1307-1310`). Guard: the denominator must exceed **1 % of the session's median positive protein score**, a relative threshold "because the score's scale is set by the L2 normalisation and is not knowable a priori" (`band_scores.py:22-23, 94-118`).
- Status: the axes were **SHELVED by decision**; branch `feat/band-score-axes` (17 commits, 1828 tests green) is parked and unmerged (`RESEARCH_NOTEBOOK.md:1180-1184`). **Flag:** that branch is *not present in this clone* — only `band_scores.py` was retained on `main` (commit `c02d2b7`). Presenter to confirm the branch still exists before claiming it is recoverable.
- **Do not draw** the score formula as a hero equation, but the caption may carry it once: `score_b = Σ_w M[w,b]·s(w) / Σ_w M[w,b]` — a confidence-weighted mean (`band_scores.py:76-91`).

**Layout**

13.333 × 7.5 in. Title band top-left, `F100` mono top-right above the right-aligned section tag `PROBLEMS`. Body from y = 1.30 in to y = 6.55 in. Takeaway strip from y = 6.65 in. Reading order A (full width, top) → B (lower left) → C (lower right).

**Panel A — the band partition** (label `A`, top-left outside the panel). Full live width 12.23 in × 1.85 in tall, y = 1.30–3.15. A single horizontal axis `Raman shift (cm⁻¹)`, linear, **400 → 3100**, ticks at 500 / 1000 / 1500 / 2000 / 2500 / 3000, bottom spine only, no gridlines. Four stacked lanes above it, each 0.34 in tall, top to bottom:

1. `Protein-specific · 14 bands`
2. `Lipid-specific · 9 bands`
3. `Nucleic-acid-specific · 8 bands`
4. `Shared · 9 bands — contribute to no class (D1)`

Each band is a 2 px vertical tick at its `center_cm1`, sitting on a 0.10 in-tall translucent span from `lo_cm1` to `hi_cm1`. Lane names sit at the left margin at LABEL size, in the lane's own value. A crimson bracket spans **1650–1690 cm⁻¹** across lanes 1 and 2 with a `PROBLEM` badge and a two-line callout to its right. One ANNOTATION line under the axis at far left: the carbohydrate note. Panel A ≈ 30 % of the body area.

**Panel B — the two scatters** (label `B`). Columns 1–7 (5.98 in wide) × 2.85 in tall, y = 3.45–6.30. Two square sub-plots side by side, each ≈ 2.55 × 2.55 in, gutter 0.30 in. Identical axes on both: x = `Protein-associated bands (relative, L2-normalised units)`, y = `Lipid-associated bands (relative, L2-normalised units)`. Left/bottom spines only, no box, no grid, no legend. Left sub-plot titled `All bands (control)` with `r = +0.93` set inside its top-left at LABEL weight; right sub-plot titled `Class-specific only (D1 — shipped)` with `r = −0.25`. Marks: small filled dots, 2.5 px, 20 % opacity, `n = 2044 cells` in ANNOTATION under each x-axis label. **If the real export is unavailable**, draw each cloud to the stated correlation and print `SCHEMATIC CLOUD — drawn to the measured r` in ANNOTATION inside the plot area, give the panel a dashed border, and draw **no numeric ticks at all** on either axis. Panel B ≈ 40 % of the body.

**Panel C — closure, and the one immune quantity** (label `C`). Columns 8–12 (4.10 in wide) × 2.40 in tall, y = 3.45–5.85 — its bottom edge deliberately stops above the locator inset. Three stacked blocks, no internal borders:

1. **Closure ledger**, a 4-row right-aligned number list with a hairline above the sum row. Rows: `Δ protein-associated +0.0014`, `Δ lipid-associated +0.0095`, `Δ nucleic-acid-assoc. −0.0054`, then `Σ = +0.0055`. One ANNOTATION caption beneath.
2. **Fix chip**, a filled rounded chip `✓ CLOSURE-IMMUNE`, then three lines of numbers for the ratio result.
3. **Withdrawn line**, struck through, at ANNOTATION size at the block's foot.

A `PAUSED`-style status chip (`PANEL` fill, dotted `NEUTRAL-3` outline) sits at the top-right of panel C reading `SHELVED — BRANCH PARKED, NOT MERGED`.

**Locator inset**: bottom-right, 2.60 × 0.52 in, right edge on the right margin, bottom edge at 6.55 in. Active segment 18. Caption `S18 · MODEL`.

**Color & style application**

- The three biomolecule classes have **no semantic hue** in this deck (principle 7), so they use the NEUTRAL value ladder plus shape and in-place labels only: protein ticks `NEUTRAL-4 #6B7480`, lipid ticks `NEUTRAL-3 #98A1AC`, nucleic-acid ticks `NEUTRAL-2 #BFC6CF`. Their `lo–hi` spans use the same hex at 25 % opacity. Lane order is fixed and each lane is directly labelled, so value order alone never has to carry it.
- The **shared lane** uses the reserved `EXCLUDED` encoding — `#98A1AC` with a 45° hatch across each span and a small `✕` on each tick — because a shared row is exactly a *dropped row*.
- The **collision bracket and badge** use `PROBLEM #C0392B`: bracket stroke 2 px, badge a 0.26 in filled rounded square with a white `!`. This is the only crimson in the figure and it is a badge over an annotation bracket, never a same-shape sibling of a data mark (deuteranopia rule).
- Panel B marks are `NEUTRAL-3 #98A1AC` at 20 % opacity in **both** sub-plots — the contrast is cloud *shape*, not colour. The two `r` values are `INK #1F2937` at LABEL weight 500.
- The **ratio block** uses `FIX #0F766E`: the `✓ CLOSURE-IMMUNE` chip is a filled `FIX` rounded chip with white text; the ratio numbers stay `INK`. `FIX` appears only as that chip, never as an area fill.
- The **95 % CI** on Δ(ratio) is drawn as a horizontal interval bar in `SIG #6A3D9A` with a filled centre marker — the reserved statistical register, correct because the result is FWER-significant. It is the only purple in the figure and does not co-occur with `FL2`.
- Structure: `PANEL #F5F7FA` fills with 1 px `RULE #C7CDD6` borders; axes, ticks and primary type `INK #1F2937`; units, captions, the withdrawn line and the status chip `INK-2 #5B6572`. Takeaway strip: 3 px left rule in `PROBLEM #C0392B`.
- Locator inset: inactive segments `NEUTRAL-1 #DDE1E7`, active segment `SOFTWARE #46618C` with a 1 px `INK` outline.
- Motifs reused: the problem badge (§6.8), the fix chip (§6.9), the `PAUSED` build-status encoding for the shelved chip (§6.11), and the locator rail (§5). No cell glyphs, no laser spots, no spectrum sparkline.
- Dark variant swaps only the base and register values per §8; hatch angles, dash patterns, marker shapes and layout are identical.

**Annotations & callouts**

- Title: `Compositional closure: L2 normalization makes biomolecule scores move against each other`
- Section tag: `PROBLEMS` · Figure ID: `F100`
- Panel A heading: `A  The band table, partitioned`
- Lane labels: `Protein-specific · 14 bands` / `Lipid-specific · 9 bands` / `Nucleic-acid-specific · 8 bands` / `Shared · 9 bands — contribute to no class (D1)`
- Axis: `Raman shift (cm⁻¹)`
- Collision callout (badge + 2 lines): `Irreducible collision` / `Protein amide I 1655 · 1670 cm⁻¹ sits on lipid cis C=C 1660 cm⁻¹ — both class-specific.`
- Under-axis note: `Carbohydrate excluded as an axis: 1 specific band (480 cm⁻¹) cannot carry one.`
- Panel B heading: `B  Same cells, two band policies`
- Sub-plot titles: `All bands (control)` · `Class-specific only (D1 — shipped)`
- In-plot numbers: `r = +0.93` · `r = −0.25`
- Axes: `Protein-associated bands (relative, L2-normalised units)` / `Lipid-associated bands (relative, L2-normalised units)`
- Under each x-axis: `n = 2044 cells · kernel cosine overlap 0.1089 (exact, grid-independent)`
- Panel C heading: `C  Closure, and the one immune quantity`
- Ledger caption: `Nuclear − cytoplasm, 259 paired cells (L2-normalised units). Protein survives FDR only, not max-stat FWER.`
- Fix chip: `✓ CLOSURE-IMMUNE`
- Ratio lines: `Lipid / Protein band ratio — the L2 scale factor cancels` / `Δ = +0.504  [95 % CI +0.397, +0.611]` / `rank-biserial +0.606 · FWER-significant, α = 0.05 · n = 258 paired cells`
- Guard note: `Denominator must exceed 1 % of the session's median positive protein score.`
- Withdrawn line: `~~"they move in opposite directions, so it isn't closure"~~ — withdrawn 2026-07-19: L2 is a sum constraint, not a common additive offset.`
- Status chip: `SHELVED — BRANCH PARKED, NOT MERGED`
- Locator caption: `S18 · MODEL`
- Takeaway strip: `L2 puts the class scores under a sum constraint — shared bands make protein and lipid nearly one variable (r = +0.93), class-specific bands decouple them (r = −0.25), and only the lipid/protein ratio is provably immune.`

**Deliberately omitted**

- The full nuclear-vs-cytoplasm gate table (three classes × CI × rank-biserial × FWER/FDR) — that is its own figure; here only the sum matters.
- The Gaussian membership kernel construction (`σ = (hi − lo)/4`, κ = 1.0 core / 0.5 extended) — Methods material, not needed for the closure claim.
- The 13-entry cited source registry and the 41-row provenance table — provenance belongs to the Band Assignments figure.
- The in-app Okabe–Ito per-class hues (`band_assignments.py:43-49`) — the deck reserves colour for semantics, so classes get the neutral ladder instead.
- The Explore UI, the CSV export column names, and the Ask-template wiring — the shelved feature's surface is irrelevant to the finding that outlived it.

**Data / assets needed**

- **Fully reproducible from the repo:** the band partition, the 9 shared centres, and the 1650–1690 cm⁻¹ collision — parse `src/raman/analysis/chem_priors/band_assignments.json` (tracked on `main`, 41 rows, fingerprint `7caa5063…`) through the one-class rule in `src/raman/analysis/chem_priors/band_scores.py:39-49`.
- **All quoted statistics** come from `RESEARCH_NOTEBOOK.md` entries dated 2026-07-19 (lines ~1178–1195 and ~1251–1314). No number in this brief is invented.
- **Panel B point clouds:** need `out/gate/band_scores_diagnostic.json`, which is **not present in this clone** (`out/gate/` does not exist). It is produced by the `band_scores` scenario in `src/raman/app/gui_capture.py`, which also is **not on `main`** — it lives on the unmerged branch `feat/band-score-axes`, likewise absent here. If the presenter cannot regenerate it, panel B must be drawn schematic per the Layout section, with the two measured `r` values printed as real numbers.
- **Source session** for any regeneration: `Save_Session_21_Date_7_7_26.zip` (~1.5 GB, not in git) — [PLACEHOLDER — presenter to supply path].
- **Optional:** `out/gate/explore_band_scores.png` — not in the repo; only needed if a thumbnail of the shelved axis UI is wanted, and it is not required by this layout.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in scientific slide, white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left: "Compositional closure: L2 normalization makes biomolecule scores move against each other"; "PROBLEMS" and "F100" top-right. Panel A, full width: a horizontal axis "Raman shift (cm⁻¹)" from 400 to 3100 with four labelled lanes of vertical band ticks — "Protein-specific · 14 bands" `#6B7480`, "Lipid-specific · 9 bands" `#98A1AC`, "Nucleic-acid-specific · 8 bands" `#BFC6CF`, and "Shared · 9 bands — contribute to no class (D1)" in `#98A1AC` with 45° hatching and small ✕ marks. A crimson `#C0392B` bracket over 1650–1690 cm⁻¹ with a filled "!" badge reads "Protein amide I 1655 · 1670 cm⁻¹ sits on lipid cis C=C 1660 cm⁻¹ — both class-specific." Panel B, lower left: two square scatterplots of grey `#98A1AC` dots, x "Protein-associated bands (relative, L2-normalised units)", y "Lipid-associated bands (relative, L2-normalised units)"; left titled "All bands (control)" with "r = +0.93" (tight positive line), right "Class-specific only (D1 — shipped)" with "r = −0.25" (loose negative cloud); "n = 2044 cells" beneath each. Panel C, lower right: a small number ledger +0.0014 / +0.0095 / −0.0054 / "Σ = +0.0055", then a teal `#0F766E` chip "✓ CLOSURE-IMMUNE" with "Δ = +0.504 [95 % CI +0.397, +0.611]". Bottom strip, 3 px crimson left rule: the takeaway sentence.

---

### F101 — A pre-registered gate that fired: the chemical feature that did not ship

**Section:** Problems · **Priority:** core · **Type:** left-to-right decision trace: pre-registered prediction -> measured paired deltas (three classes, nucleic-acid bar pointing the wrong way) -> gate verdict FAILED -> post-mortem

---

**Why this figure exists**

Every audience member sitting through a platform talk is silently asking "what stops you from shipping a feature that only looks like it works?" This is the one slide that answers it with a case where the answer cost something: a decision rule was written into the design spec *before* the measurement (`docs/superpowers/specs/2026-07-19-band-score-axes-design.md` §6), the measurement came back pointing the wrong way with a large effect, and a fully built, fully reviewed feature was shelved rather than shipped as a labelled artefact. Without this figure the presenter has only assertions of rigour; with it, the rigour is demonstrated on a feature that lost. It also does a second job the deck needs: it shows a *self-correction*, where the follow-up audit moved the diagnosis from "the method is broken" to "the control cannot decide this question" — the band set reports RNA as well as DNA, and cytoplasm is dense with ribosomal RNA — and it models the reporting detail that all three raw p-values sat on the permutation resolution floor, so the honest claim is `p < 1e-4`, never `p = 1e-4`.

**The one takeaway**

*A biological control written down before the data came back backwards (rank-biserial −0.892 on 259 paired cells), so the finished feature was shelved — and the audit showed the control's premise, not the code, was wrong.*

---

**What it must show**

All values below are verified against the repo. Source lines are `RESEARCH_NOTEBOOK.md` (repo root) unless stated.

- **The pre-registered rule, quoted, marked as written first.** Spec §6, `docs/superpowers/specs/2026-07-19-band-score-axes-design.md:207-210`, restated at `RESEARCH_NOTEBOOK.md:1224-1226`: the nucleic-acid score must be **higher** in nuclear points than cytoplasmic points of the same cell; "if it fails, the axes ship disabled or not at all rather than shipping a labelled artefact." VERIFIED.
- **The design of the test.** 259 paired cells; 1,785 cells excluded as single-region; 400 nuclear points vs 4,839 cytoplasm points; paired within cell; `group_stats.paired_permutation_test(n_perm=10000, alpha=0.05, seed=0)`, bootstrap 95 % CI at `n_boot = 2000` (`RESEARCH_NOTEBOOK.md:1265-1269`). Function signature VERIFIED at `src/raman/analysis/group_stats.py:434-435`. Point→region labelling chain VERIFIED: `src/raman/imaging/nucleus_points.py:14` `reconstruct_point_positions`, `:40` `label_points`, `:52` `paired_cell_deltas`.
- **The three measured paired deltas (nuclear − cytoplasm), with CI, effect size and verdict** (`RESEARCH_NOTEBOOK.md:1271-1275`). VERIFIED:
  - protein-associated bands — Δ **+0.001449**, 95 % CI [+0.00119, +0.00172], rank-biserial **+0.647**, **FWER no / FDR yes**
  - lipid-associated bands — Δ **+0.009486**, 95 % CI [+0.00828, +0.01065], rank-biserial **+0.877**, **FWER yes**
  - nucleic-acid-associated bands — Δ **−0.005435**, 95 % CI [−0.00610, −0.00473], rank-biserial **−0.892**, **FWER yes**
- **That the nucleic-acid bar points opposite to the pre-registered arrow**, and that the reversal is not marginal: |Δ| is about **18 %** of the median nucleic-acid point score, 0.0303 (IQR 0.0088) (`RESEARCH_NOTEBOOK.md:1275, 1285-1287`). VERIFIED.
- **The honest-p callout.** All three raw p sit at the permutation resolution floor: `p_raw = (count_ge + 1)/(n_perm + 1)`, zero permutations reached the observed statistic, so **p < 1e-4**, not p = 1e-4 (`RESEARCH_NOTEBOOK.md:1277-1280`). Formula VERIFIED at `src/raman/analysis/group_stats.py:89`.
- **Why protein is drawn as not-significant.** This project decides significance under dependence (max-statistic FWER primary). Protein's |Δ| = 0.001449 loses to a max-null threshold of **0.001643** and survives only permutation-FDR (`RESEARCH_NOTEBOOK.md:1281-1284`). VERIFIED.
- **The verdict and its cost.** "Gate decision: FAILED — do not ship the axes as-is" (`RESEARCH_NOTEBOOK.md:1289`). Built and reviewed on branch `feat/band-score-axes`, **17 commits, 1,828 tests green, not merged** (`RESEARCH_NOTEBOOK.md:1180-1184`). VERIFIED as a notebook record. **CAVEAT for the presenter:** that branch is not present in this clone (`git branch -a` lists only `main`, two `worktree-agent-*` branches, and `origin/{main, feat/band-assignments-tab, feat/phase2-tab}`) — quote the number from the notebook, do not promise a live branch on screen.
- **CORRECTION to the supplied research material.** The claim "only the lab record and the audit figure came onto main" was true on 2026-07-19 but is now incomplete: commit **c02d2b7** (2026-07-20, *"retain the band_scores projection from the shelved band-score feature"*) landed the pure, Qt-free projection module on main — `src/raman/analysis/chem_priors/band_scores.py` **+ 14 tests**, additive only, no existing file touched. The **UI/axes** stayed parked; the reusable arithmetic was salvaged. VERIFIED by `git show --stat c02d2b7`. This belongs on the figure: it is the honest version of "shelved".
- **The post-mortem, including what was withdrawn.** The audit established **no coordinate-frame bug and no gross labelling defect** (`RESEARCH_NOTEBOOK.md:1332-1337`); the earlier suspicion that the shipped Nuclear-vs-Cytoplasm Ask template was compromised was **withdrawn** — 7.6 % of points nuclear against an 8.7 % nuclear area fraction, i.e. the labelling behaves exactly as the mask geometry predicts (`RESEARCH_NOTEBOOK.md:1320-1327, 1202-1204`). VERIFIED.
- **The revised diagnosis, verbatim in substance.** The "nucleic-acid-associated" set reports **RNA as well as DNA**, and the cytoplasm is dense with ribosomal RNA, so a negative delta is a plausible biological result; "the pre-registered prediction was naive about what the band set measures" (`RESEARCH_NOTEBOOK.md:1342-1348`). VERIFIED. The eight class-specific nucleic-acid band centres are **668, 728, 785, 811, 1094, 1372, 1480, 1578 cm⁻¹** — VERIFIED by reading `src/raman/analysis/chem_priors/band_assignments.json` (41 rows total; 8 nucleic-acid-only rows; two further nucleic-acid rows at 1240 and 1340 cm⁻¹ are multi-class and are dropped by decision D1). The 2026-07-21 curation pass added **811 cm⁻¹, the RNA A-form backbone row** — which *strengthens* this diagnosis rather than disturbing it: the class-specific set now explicitly carries an RNA-only marker.
- **The forward-looking close.** "the gate result stands as recorded … but the reason is now 'the control cannot decide this' rather than 'the axes are wrong'. … The next step is to design a control the band scores could actually fail" (`RESEARCH_NOTEBOOK.md:1353-1356`). VERIFIED.

*Deliberately not on this figure although verified:* the compositional-closure candidate explanation (`:1299-1305`) and the closure-immune lipid/protein ratio result, Δ +0.504 [+0.397, +0.611], rb +0.606, FWER yes, 258 paired cells (`:1307-1310`). Both are real and both belong in speaker notes or a companion figure — they are a second takeaway, and this figure gets one.

---

**Layout**

Canvas 13.333 × 7.5 in. Title band, body 1.30–5.90 in, locator inset 6.03–6.55 in bottom-right, takeaway strip from 6.65 in. Four stops read strictly left→right, snapped to the 12-column grid (col width 0.82 in, gutter 0.22 in), each panel `PANEL` fill with a 1 px `RULE` border, inner padding 0.18 in. Panel letters **A B C D** at HEAD size, top-left, outside each box.

- **A — "Pre-registered" (columns 1–3, ≈2.90 in wide, 24 % of body width).** Top: an ALL-CAPS status chip `WRITTEN BEFORE THE DATA` (LABEL size, +40/1000 letterspacing, `INK` on `NEUTRAL-1`). Below it the quoted rule in LABEL, 3 lines max. Below that, a **schematic of the comparison, not to scale**: one cell glyph (spindly pHDF-like, aspect ≈ 4 per the measured median 1.50 / p90 2.75 bounding-box aspect — draw it elongated, not a round Huh7), 2 px `CELL-EDGE` outline, `BF` fill; one off-centre `NUCLEUS` ellipse; **three** filled `RAMAN-532` acquired-point disks inside the nucleus and **six** outside it, each with the 1 px `PAPER` halo, carrying `not to scale`. A dashed 1.5 px `INK-2` open-headed arrow runs from a cytoplasm disk up to a nuclear disk, labelled `predicted: nucleic-acid score HIGHER inside`. Footer line in ANNOTATION `INK-2`: the n's.
- **B — "Measured" (columns 4–7, ≈3.94 in, 32 %).** A horizontal paired-delta chart, the visual centre of the figure. Three rows top→bottom: `protein-associated`, `lipid-associated`, `nucleic-acid-associated`. Bars grow from a 1.5 px `INK` zero line. **x-axis:** `Δ band score, nuclear − cytoplasm (L2-normalised, unitless)`, range **−0.007 to +0.011**, four ticks only: `−0.005`, `0`, `+0.005`, `+0.010`; no gridlines, no top/right spines. Bar height 0.30 in, row pitch 0.55 in. Each bar carries a 1.5 px CI whisker with end caps at the stated limits (the protein CI is genuinely short — draw it, do not exaggerate it). Direct labels sit at the row's outboard end in ANNOTATION: `Δ +0.001449 · rb +0.647`, `Δ +0.009486 · rb +0.877`, `Δ −0.005435 · rb −0.892`. A ghost of the prediction — a dashed `INK-2` open arrow at +x, 0.20 in above the nucleic-acid row, labelled `predicted →` — sits directly over a bar that runs the other way; that collision is the figure's whole optical argument. Below the axis, one ANNOTATION rule-bracketed footnote block, 2 lines.
- **C — "Gate" (columns 8–9, ≈1.86 in, 15 %).** Vertically centred stack. A `GATE` diamond, 0.55 in across, `PANEL` fill, `INK` outline, containing `Nucleic-acid Δ > 0?` in ANNOTATION. Pass arm exits right as a 0.28 in `NEUTRAL-3` stub ending in `PASS — ship the axes`, `NEUTRAL-4` text (untaken). Reject arm exits **down** as a 2 px dashed `PROBLEM` arrow to a verdict block: problem badge (`!`) + `GATE FAILED` in `PROBLEM`, then three ANNOTATION lines.
- **D — "Post-mortem" (columns 10–12, ≈2.90 in, 24 %).** Text-only, four stacked lines with 0.16 in leading. Line 1 is the withdrawn diagnosis, struck through, in `PROBLEM`. Line 2 is a `FIX` chip (`✓ CORRECTED`) followed by the revised diagnosis in `INK` LABEL. Lines 3–4 are the mechanism and the withdrawn suspicion, ANNOTATION `INK-2`. A closing next-step line sits at the panel foot in LABEL weight. Top-right of the panel carries an ordering chip `AFTER THE AUDIT` (no dates — §7).
- **Connectors:** three 2 px solid `INK` causality arrows with filled triangular heads sit in the panel gutters at mid-body height, verbs above them in ANNOTATION `INK-2`: `measure`, `decide`, `audit`.
- **Locator inset:** 18-segment rail, bottom-right, active run = the modelling stages, caption `S## · MODEL` where `S##` is `[PLACEHOLDER — presenter to supply]` (confirm the stage number against F19).

---

**Color & style application**

- `PROBLEM` `#C0392B` — the reject arm (dashed), the problem badge, `GATE FAILED`, the wrong-direction badge on the nucleic-acid row, and the struck-through withdrawn diagnosis in D. Crimson only ever appears here as a badge or a struck element, per the deuteranopia carve-out that names F101 explicitly.
- `SIG` `#6A3D9A` — solid fill for the two bars that survive max-statistic FWER (lipid, nucleic acid), each with a filled end marker.
- `NS` `#BFC6CF` — open/unfilled bar with a 1 px `NEUTRAL-3` `#98A1AC` stroke for **protein**, which is FDR-only. Redundant encoding: fill state + the in-place text `FDR only — fails FWER`.
- `FIX` `#0F766E` — one filled chip `✓ CORRECTED` in D, and nothing else. No teal area fills anywhere.
- `RAMAN-532` `#17A81A` — acquired-point disks in A only, filled per the target-state rule. It never touches a bar, an axis, or a badge.
- `CELL-EDGE` `#E8B10A` 2 px closed outline and `NUCLEUS` `#00A6C0` 1.5 px ellipse at 18 % tint — the standard cell + nucleus motifs, in A only.
- `INK` `#1F2937` / `INK-2` `#5B6572` — type, zero line, causality arrows, the prediction ghost arrow (dashed, so it can never be read as the `PREDICTED` model-output register).
- `NEUTRAL-1..4` — the status chips and the untaken PASS stub.
- Motifs reused: cell glyph, nucleus glyph, laser-spot/acquired-point glyph, gate diamond, problem badge, fix badge, causality arrow, locator inset. Flat only; no shadows, no rounded elevation cards.

---

**Annotations & callouts**

Literal text, in reading order.

- Title: `A pre-registered gate that fired: the chemical feature that did not ship`
- Section tag: `PROBLEMS` · Figure ID: `F101`
- **A** chip: `WRITTEN BEFORE THE DATA`
- **A** quote: `Before the axes ship, a biological positive control must show the nucleic-acid score is HIGHER in nuclear points than in cytoplasmic points of the same cell.` / `If it fails, the axes ship disabled or not at all rather than shipping a labelled artefact.` / `— design spec §6, band-score axes`
- **A** arrow label: `predicted: nucleic-acid score HIGHER inside`
- **A** glyph note: `not to scale`
- **A** footer: `259 paired cells · 400 nuclear vs 4,839 cytoplasm points · 1,785 cells excluded as single-region`
- **B** panel head: `Measured paired deltas`
- **B** rows: `protein-associated bands` / `lipid-associated bands` / `nucleic-acid-associated bands`
- **B** row values: `Δ +0.001449  [+0.00119, +0.00172]  rb +0.647` / `Δ +0.009486  [+0.00828, +0.01065]  rb +0.877` / `Δ −0.005435  [−0.00610, −0.00473]  rb −0.892`
- **B** protein tag: `FDR only — fails FWER (|Δ| 0.001449 vs max-null 0.001643)`
- **B** nucleic-acid badge: `!` + `WRONG DIRECTION`
- **B** ghost arrow: `predicted →`
- **B** x-axis: `Δ band score, nuclear − cytoplasm (L2-normalised, unitless)`
- **B** footnote block: `Sign-flip permutation, n_perm = 10,000, seed = 0; bootstrap 95 % CI, n_boot = 2,000. Significance under dependence: max-statistic FWER primary.` / `All three raw p sit at the permutation floor — p_raw = (count_ge + 1)/(n_perm + 1), zero permutations reached the observed statistic. The claim is p < 1e-4, not p = 1e-4.`
- **B** effect note: `|Δ| is ≈18 % of the median nucleic-acid point score (0.0303, IQR 0.0088)`
- **C** diamond: `Nucleic-acid Δ > 0?`
- **C** untaken arm: `PASS — ship the axes`
- **C** taken arm: `REJECT`
- **C** verdict: `GATE FAILED` / `Feature shelved, not merged` / `17 commits · 1,828 tests green` / `Retained on main: band_scores.py (pure projection) + 14 tests`
- **D** chip: `AFTER THE AUDIT`
- **D** line 1 (struck): `~~the axes are wrong~~`
- **D** line 2: `✓ CORRECTED` + `the control cannot decide this`
- **D** line 3: `Audit: no coordinate-frame bug, no gross labelling defect.`
- **D** line 4: `"Nucleic-acid-associated" bands (668, 728, 785, 1094, 1372, 1480, 1578 cm⁻¹) report RNA as well as DNA — and cytoplasm is dense with ribosomal RNA.`
- **D** withdrawn: `Withdrawn: the suspicion that the shipped Nuclear-vs-Cytoplasm template was compromised — 7.6 % nuclear points against an 8.7 % nuclear area fraction.`
- **D** close: `Next: design a control the band scores could actually fail.`
- Locator caption: `S## · MODEL` — `[PLACEHOLDER — presenter to supply]`
- Takeaway strip (3 px `PROBLEM` left rule): `The control was written first, the answer came back backwards at rank-biserial −0.892, and the finished feature was shelved — then the audit showed the control, not the code, was wrong.`

---

**Deliberately omitted**

- The compositional-closure explanation and the closure-immune lipid/protein ratio result (Δ +0.504, rb +0.606, FWER yes) — a genuine second takeaway; it gets its own figure or the speaker notes.
- The D1 diagnostic numbers (kernel overlap 0.1089; per-cell r −0.2493 specific-only vs +0.9275 all-bands) — a different claim about the assignment table, not about this gate.
- The nucleus-mask quality findings (8,366 components for ~6,400 cells; 46.5 % of nuclear pixels outside any cell) and `docs/audit/2026-07-19-nucleus-mask-audit.png` — the audit's *conclusion* is what this figure needs, not its evidence.
- Dates on each stop — §7 bans dates inside the graphic; the ordering chips `WRITTEN BEFORE THE DATA` / `AFTER THE AUDIT` carry the temporal claim instead.
- A legend — three bars with in-place labels and two fill states do not need one.

---

**Data / assets needed**

- **None that must be re-measured.** Every number is already in `C:/Code/Single Cell Area Scan Raman & Fluorescence Overlay Project/RESEARCH_NOTEBOOK.md:1265-1356`; the pre-registered rule is in `docs/superpowers/specs/2026-07-19-band-score-axes-design.md:207-210` (that file also carries a SHELVED banner at its head).
- **Not in the repo:** the source artefact `out/gate/band_scores_diagnostic.json` — `out/` is not tracked (the repo backs up source only), and it does not exist in this working tree. If the presenter wants the raw JSON on a backup slide it must be regenerated by re-running the `band_scores` capture scenario, which lives on the parked branch (`_SCENARIOS` in `src/raman/app/gui_capture.py` on `main` has no `band_scores` entry — VERIFIED). The notebook table is the citable record.
- **Optional, exists:** `docs/audit/2026-07-19-nucleus-mask-audit.png` (nucleus mask over brightfield with cell outlines) — only if a backup slide needs the audit evidence; keep it off F101.
- Panel A's cell drawing is **schematic**, not a micrograph — no image export needed. Because it is schematic and not measured, it carries `not to scale`; the deltas in B are measured and carry no such mark.

---

**Prompt for a graphics AI**

Draw a flat 16:9 slide figure, 13.333 × 7.5 in, white `#FFFFFF` background, Inter font, no shadows or 3D. Title top-left, 28 pt: "A pre-registered gate that fired: the chemical feature that did not ship"; right-aligned tag "PROBLEMS" and ID "F101". Body is four left-to-right panels with `#F5F7FA` fill and 1 px `#C7CDD6` borders, joined by three dark `#1F2937` arrows labelled "measure", "decide", "audit". Panel A (narrow): chip "WRITTEN BEFORE THE DATA", a quoted rule, and a schematic elongated cell outlined 2 px amber `#E8B10A` with a cyan `#00A6C0` nucleus ellipse, three green `#17A81A` filled dots inside it and six outside, plus a dashed grey up-arrow reading "predicted: nucleic-acid score HIGHER inside". Panel B (widest): a horizontal bar chart from a zero line, x-axis "Δ band score, nuclear − cytoplasm (L2-normalised, unitless)" spanning −0.007 to +0.011 with ticks −0.005, 0, +0.005, +0.010. Rows: "protein-associated bands" (+0.001449, open grey bar, `#BFC6CF`), "lipid-associated bands" (+0.009486, solid purple `#6A3D9A`), "nucleic-acid-associated bands" (−0.005435, solid purple, pointing LEFT, tagged with a crimson `#C0392B` badge "WRONG DIRECTION"). Add 95 % CI whiskers. Panel C: an outlined diamond "Nucleic-acid Δ > 0?" with a greyed right stub "PASS — ship the axes" and a dashed crimson down-arrow to "GATE FAILED / Feature shelved, not merged". Panel D: struck-through crimson "the axes are wrong", then a teal `#0F766E` chip "✓ CORRECTED" beside "the control cannot decide this". Bottom strip, 3 px crimson left rule, 20 pt: the takeaway sentence.

---

### F102 — The benchmark that measured half the work: 'Open well' costs 36 s, not 12.6 s

**Section:** Problems · **Priority:** supporting · **Type:** stacked bars (self-swap vs cross-well arms, load vs rebuild) with the documented 12.6 s as a dashed line, plus the re-scoped order of work

**Why this figure exists**

The audience has just seen a desktop app that opens one well of cells at a time, and the obvious question is "why is a caching milestone in your thesis timeline at all?" This figure answers a sharper one: the caching milestone was justified in every planning document by a single quoted number — `swap-in ≈ 12.6 s` — and that number was measured by a benchmark that reloaded the *same* well, so the rebuild it was supposed to time short-circuited on an unchanged staleness signature. Instrumenting the real path with a subclass of the production driver put the true well→well cost at 36.3 s: 13.2 s load plus 23.1 s rebuild. Without this figure, a listener hears "I deferred a performance feature" as drift; with it, they hear a measurement reversing a plan before it was built over the analysis choke-point that protects the scientific result. It is also the cheapest way to introduce the seven pre-existing correctness bugs the reconnaissance surfaced, two of which silently corrupted data across session opens.

**The one takeaway**

*The benchmark swapped a well with itself, so the rebuild never ran — a real well→well "Open well" costs 36.3 s, not the documented 12.6 s, and a perfect cache could remove only the 23.1 s rebuild half.*

**What it must show**

All numbers below are verified in `docs/superpowers/specs/2026-07-20-m4-swap-cost-measurement-and-rescope.md` (§1 table, lines 19–24) and re-stated in `RESEARCH_NOTEBOOK.md` (entry "2026-07-20 — What 'Open well' actually costs"). Note the research packet cited a `2026-07-21-…` filename; the file on disk is dated **2026-07-20**.

- **SELF-swap arm** (what the docs quoted): load **13,070 ms** + rebuild **11 ms** (no-op) = **13,081 ms** total swap-in.
- **CROSS-WELL arm** (a real "Open well"): load **13,168 ms** + rebuild **23,091 ms** = **36,258 ms** total swap-in.
- **Documented baseline: 12.6 s**, quoted at `docs/superpowers/specs/2026-07-20-phase1-container-design-decisions.md:97`, `docs/superpowers/handoff-staleness-signature-prompt.md:15`, and `RESEARCH_NOTEBOOK.md:218,408`.
- **Design target for comparison: swap-in < 500 ms** (same phase-1 doc, `:97`).
- **Same-run reference points:** cold session load **21,880 ms**; uncontended cold build **19,717 ms**. The in-swap build (23.1 s) exceeds the cold build by ~3.4 s because two `build_art_from_merged` passes run concurrently on a cross-well swap (`Task.cancel()` is cooperative-only; `_compute` never checks it — verified at `src/raman/core/qt_worker.py`, `cancel_group`).
- **Root cause, three lines:** `scripts/bench_swap.py` times a *self*-swap (verified — its own docstring says "times a SELF-SWAP (reload the same well)"); the rebuild is gated on `recipe.signature() != art["built_from"]` (now at `src/raman/app/explore_window.py:1858`, the spec cites the pre-drift `:1846-1848`); identical content reproduces an identical signature, so the forced sync rebuild returns in 11 ms.
- **Structural ceiling:** a perfect built-art cache removes only the rebuild, reaching ~13.2 s, and *cannot* remove the load, because the cache key is derived from the loaded state (`recipe_from_explore_state` reads `band_results`, `labels`, `mosaic_cells`, `um_per_px`) — spec §1b.
- **Re-scoped order of work, verbatim from spec §2:** (A) correct the record → (B) fix the correctness bugs → (C) take the free performance wins → (D) re-measure → (E) make the swap async so it feels instant → (F) only then re-evaluate the persistence layer.
- **Status of the order of work at HEAD `9bd78f9` (verified by `git log`):** A done (`fe28437`), B done for six of seven bugs (`9a4c9d4` B1+B2, `4bbb1e4` B3, `fd7cc15` B4+B5, `9bd78f9` B7); **B6 still open** — the empty-ids branch of `analysis_ingest.py` (return dict at `:136-144`) omits `n_gate_out_of_round`, which the normal branch emits at `:219`, so the art's key set is not constant. C–F not started; F is DEFERRED, not cancelled.
- **The two data-touching bugs, stated with their current status:** **B1** a session whose `labels.npz` is missing *or fails to decode* silently inherited the previous session's segmentation mask — **fixed**, `targeting_session.py:848` now assigns unconditionally; **B2** `background_spectrum`, the RAW-arm subtrahend (1 writer, 4 readers), was never reset on load — **fixed**, `targeting_session.py:1187`. Both were *within-run* carryovers: nothing written to disk was ever wrong (spec §3, "Data-integrity implication").
- **Correction to the research packet:** the spec now lists **seven** bugs (B1–B7); "six" was the count before B7 (the same carryover on the nucleus mask, which feeds the Ask tab's nuclear-vs-cytoplasm test) was found while fixing B1.
- **Method chip:** `n = 2 per arm · real 1.5 GB session Save_Session_21_Date_7_7_26.zip · subclass of the production WellSwapDriver, overriding only _materialize_destination`.

**Layout**

Canvas 13.333 × 7.5 in. Standard TITLE band, `F102` top-right above the section tag `PROBLEMS`.

**BODY (y = 1.30 → 6.55 in), split 8 + 4 columns.**

*Panel A — left, 8 columns (≈ 6.8 in wide, ≈ 3.6 in tall), the chart, ~50 % of the body area.* A horizontal stacked bar chart, two bars only.
- x-axis: `Swap-in wall clock (s)`, range 0 → 40, ticks at 0, 10, 20, 30, 40 (5 ticks max, no minor ticks, no top/right spines, no gridlines except one hairline at each labelled tick in `RULE`).
- y-axis: two categories, no axis line. Top bar `SELF-swap — bench_swap.py reloads the SAME well`; bottom bar `CROSS-WELL — a real "Open well"`. Bar height 0.62 in, gap 0.34 in.
- Each bar is stacked left→right: **Load** segment then **Rebuild** segment. Top bar: Load 13.07 s, Rebuild 0.011 s (invisible at scale — draw as a 2 px vertical tick at the bar's right end with a 0.5 in leader to the annotation).
- Bottom bar: Load 13.168 s, Rebuild 23.091 s; total `36.3 s` set at the bar's right end.
- A dashed vertical line at **x = 12.6 s** spanning both bars, labelled above the top bar.
- A small upward caret under the bottom bar at **x = 13.2 s** (the load/rebuild boundary) with a two-line annotation beneath the axis.
- Under the axis label, one ANNOTATION footnote line with the reference points and the < 500 ms target.

*Panel B — right, 4 columns (≈ 3.2 in wide), ~20 % of the body.* Two stacked blocks with 0.26 in vertical gutter.
- **B-top, "Why the number was half"**: three numbered ANNOTATION lines in a `PANEL`-filled block, the middle one a single mono code line.
- **B-bottom, "What the recon found"**: heading, then three short rows — one FIX chip row, one FIX chip row, one OPEN chip row (see Annotations).

*Bottom strip — full width minus the locator, y ≈ 5.55 → 6.20 in, ~12 % of the body.* Six equal chips left→right labelled A…F, 1.45 in wide × 0.55 in tall, 0.12 in gaps, reading strictly left→right, each with a 4 px left accent bar and a 4 px bottom build-status stripe. A→B carry a done stripe; C→F carry a vertical-hatched not-built stripe; F additionally carries the word `DEFERRED` in ANNOTATION caps at its bottom-right.

*Locator inset:* bottom-right at the mandated position and size (2.60 × 0.52 in), 18-segment rail, active segment(s) = the RE-JOIN stage that owns "load session → rebuild analysis art", caption `S## · RE-JOIN` where the stage number is fixed by F19's master rail — write `[PLACEHOLDER — presenter to supply]` in place of `##` if F19 is not final. The bottom strip stops 0.30 in short of the inset's left edge.

*TAKEAWAY strip:* full width from y = 6.65 in, 3 px left rule in `PROBLEM` `#C0392B`.

Reading order: title → Panel A bars → dashed 12.6 s line → Panel B root cause → bottom A–F strip → takeaway.

**Color & style application**

- **Load segment** — `NEUTRAL-2` `#BFC6CF` (dark: `#454E59`), 1 px `RULE` `#C7CDD6` border. **Rebuild segment** — `NEUTRAL-4` `#6B7480` (dark: `#98A1AC`). Non-semantic categories, so the neutral value ladder plus in-place text labels, exactly per §2.6; ≈30 L* apart, so the pair survives greyscale. No hatch on either (45°/−45°/vertical are reserved encodings).
- **Documented 12.6 s line, the short-circuit tick, its `✕`, and the takeaway's left rule** — `PROBLEM` `#C0392B` (dark `#E8695B`), because the wrong number is the defect this figure indicts. `PROBLEM` appears only as a dashed rule, a `✕`, a badge outline and short annotation type — never as a bar fill, so it is never a same-shape sibling of any other mark.
- **Fix badges (B1, B2)** — §6.9 fix badge: 0.26 in `FIX` `#0F766E` (dark `#31A79D`) rounded square, white `✓`, word `FIXED` in ANNOTATION caps.
- **Open badge (B6)** — §6.9 open form: `PANEL` `#F5F7FA` fill with a 1.5 px `PROBLEM` outline and a `PROBLEM` `!`, word `OPEN`.
- **A–F chips** — architecture layer-block treatment (§6.11) without the package/role split: `PANEL` fill, 1 px `RULE` border, 4 px left accent in `SOFTWARE` `#46618C` (dark `#7C9BC9`); build-status stripe solid `SOFTWARE` for A and B (done), vertical-hatched `NEUTRAL-3` `#98A1AC` for C–F (specified, not built).
- **Type** — Inter throughout; JetBrains Mono at the same pt size for the literal machine strings only (`bench_swap.py`, `recipe.signature() != art["built_from"]`, `WellSwapDriver._materialize_destination`, `analysis_ingest.py`, `preprocess.py`, `Save_Session_21_Date_7_7_26.zip`). The two numbers the figure is about — `36.3 s` and `12.6 s` — are LABEL weight 500; everything else 400.
- **Motifs reused:** problem badge (§6.8), fix badge (§6.9), architecture layer-block status stripe (§6.11), locator inset (§5). **No** green anywhere in this figure — `RAMAN-532` has no referent here, which also removes the green/crimson deuteranopia risk entirely.

**Annotations & callouts**

- Title: `The benchmark that measured half the work: "Open well" costs 36 s, not 12.6 s`
- Panel A axis: `Swap-in wall clock (s)`
- Bar 1 category: `SELF-swap — bench_swap.py reloads the SAME well`
- Bar 1 segments: `Load 13.07 s` · leader to `Rebuild 11 ms — short-circuited ✕`
- Bar 2 category: `CROSS-WELL — a real "Open well"`
- Bar 2 segments: `Load 13.17 s` · `Rebuild 23.09 s` · end label `36.3 s`
- Dashed line label: `Documented baseline 12.6 s — load only, zero rebuild time`
- Caret annotation at 13.2 s: `A perfect built-art cache stops here (13.2 s).` / `The cache key is derived from the loaded state, so the load cannot be cached away.`
- Panel A footnote: `Same run: cold session load 21.9 s · uncontended cold build 19.7 s. Design target: swap-in < 0.5 s.`
- Panel A method chip: `n = 2 per arm · 1.5 GB session Save_Session_21_Date_7_7_26.zip · subclass of the production WellSwapDriver, overriding only _materialize_destination`
- Panel B-top heading: `Why the number was half`
  1. `The bench swaps a well with ITSELF.`
  2. `recipe.signature() != art["built_from"]`  (mono)
  3. `Identical content → identical signature → the forced rebuild returns in 11 ms.`
- Panel B-bottom heading: `What reconnaissance found: 7 pre-existing bugs, 2 touching data`
  - `FIXED  B1 — a session with an undecodable labels.npz inherited the PREVIOUS well's segmentation mask`
  - `FIXED  B2 — background_spectrum, the RAW-arm subtrahend, was never reset on load`
  - `OPEN  B6 — the art's key set is not constant (empty-ids branch drops n_gate_out_of_round)`
  - `Within-run carryovers only — nothing written to disk was ever wrong.`
- Bottom strip heading (ANNOTATION caps, above the chips): `RE-SCOPED ORDER OF WORK`
  - `A · Correct the record` · `B · Fix the correctness bugs` · `C · Take the free performance wins` · `D · Re-measure` · `E · Make the swap async` · `F · Re-evaluate the cache` + `DEFERRED`
- Section tag: `PROBLEMS` · Figure ID: `F102` · Locator caption: `S## · RE-JOIN`
- Takeaway: `The benchmark swapped a well with itself, so the rebuild never ran: a real well→well "Open well" costs 36.3 s, not 12.6 s — and a perfect cache removes only the 23.1 s rebuild half.`

**Deliberately omitted**

- The cold-load / cold-build bars (21.9 s, 19.7 s) — kept as a footnote line, since two extra bars would triple the marks for a reference point.
- The 3.4 s concurrency overshoot and the two concurrent `build_art_from_merged` passes — a second finding, so a second figure; here it is speaker notes only.
- The per-cell `pybaselines.Baseline` inefficiency (~2,045 calls, ~7,300 arPLS solves, `preprocess.py:221` / `analysis_ingest.py:190`) — that is what step C buys, not what this figure claims.
- Bugs B3, B4, B5, B7 — listed only as the count "7 pre-existing bugs", because only the two data-touching ones carry the scientific point.
- The mandatory cache guards G1–G8 (spec §4) — they belong to the Planning section, not to the measurement.
- The `GLError 1282` / offscreen-Qt method gotcha — a method footnote, not a takeaway; keep it in the speaker notes.

**Data / assets needed**

None to draw — every value is in this brief and verified. Provenance for the speaker: `docs/superpowers/specs/2026-07-20-m4-swap-cost-measurement-and-rescope.md` (§1 table lines 19–24; §2 order of work lines 61–63; §3 bugs), `docs/superpowers/specs/2026-07-20-phase1-container-design-decisions.md:97` (the 12.6 s quote and the < 500 ms target), `RESEARCH_NOTEBOOK.md` entry "2026-07-20 — What 'Open well' actually costs". Only presenter-supplied item: the `S##` stage number in the locator caption, from the final F19 master rail. The raw session file `Save_Session_21_Date_7_7_26.zip` is not in git and is not needed.

**Prompt for a graphics AI**

Draw a flat 13.333 × 7.5 in slide figure, white `#FFFFFF`, Inter type, no shadows or 3D. Title top-left, 28 pt: `The benchmark that measured half the work: "Open well" costs 36 s, not 12.6 s`; `F102` and `PROBLEMS` top-right in `#5B6572`. Left two-thirds: a horizontal stacked bar chart, x-axis `Swap-in wall clock (s)` 0–40 with ticks at 0/10/20/30/40, no top or right spines. Top bar `SELF-swap — bench_swap.py reloads the SAME well`: a `#BFC6CF` segment labelled `Load 13.07 s` ending at 13.1, plus a 2 px `#C0392B` tick with a leader reading `Rebuild 11 ms — short-circuited ✕`. Bottom bar `CROSS-WELL — a real "Open well"`: `#BFC6CF` `Load 13.17 s` then `#6B7480` `Rebuild 23.09 s`, end label `36.3 s` in weight 500. A dashed 2 px `#C0392B` vertical line at x = 12.6 labelled `Documented baseline 12.6 s — load only, zero rebuild time`. Right third: a `#F5F7FA` block `Why the number was half` with three short lines, the middle in monospace: `recipe.signature() != art["built_from"]`; beneath it three status rows with small `#0F766E` `✓ FIXED` chips and one white chip outlined `#C0392B` `! OPEN`. Across the bottom, six equal `#F5F7FA` chips with `#46618C` left accents, labelled `A · Correct the record` through `F · Re-evaluate the cache (DEFERRED)`. Bottom takeaway strip with a 3 px `#C0392B` left rule, 20 pt weight 600.

---
